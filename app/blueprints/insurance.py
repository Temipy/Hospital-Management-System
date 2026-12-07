from datetime import date, datetime
from functools import wraps

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.models import (
    BillingRecord,
    Insurance,
    InsuranceClaim,
    InsuranceClaimStatus,
    Patient,
    PatientInsurance,
    UserRole,
    db,
)
from app.utils.audit_logger import log_audit


insurance_bp = Blueprint(
    'insurance',
    __name__,
    url_prefix='/insurance',
    template_folder='../templates',
)


def _staff_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role not in (
            UserRole.ADMIN,
            UserRole.RECEPTIONIST,
        ):
            flash('You do not have permission to access insurance claims.', 'danger')
            return redirect(url_for('main.dashboard'))
        return f(*args, **kwargs)
    return decorated


def _admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != UserRole.ADMIN:
            flash('Only administrators can change claim decisions.', 'danger')
            return redirect(url_for('insurance.claims'))
        return f(*args, **kwargs)
    return decorated


def _active_policy_for(patient_id):
    today = date.today()
    return PatientInsurance.query.filter(
        PatientInsurance.patient_id == patient_id,
        PatientInsurance.is_active.is_(True),
        PatientInsurance.start_date <= today,
        db.or_(
            PatientInsurance.expiry_date.is_(None),
            PatientInsurance.expiry_date >= today,
        ),
    ).all()


@insurance_bp.route('/claims')
@login_required
@_staff_required
def claims():
    status = request.args.get('status', 'all')
    query = InsuranceClaim.query
    if status != 'all':
        query = query.filter_by(status=status)

    claims_list = query.order_by(InsuranceClaim.created_at.desc()).paginate(
        page=request.args.get('page', 1, type=int),
        per_page=10,
    )
    return render_template(
        'insurance/claims.html',
        claims=claims_list,
        status_filter=status,
        statuses=InsuranceClaimStatus,
    )


@insurance_bp.route('/claims/create/<int:bill_id>', methods=['GET', 'POST'])
@login_required
@_staff_required
def create_claim(bill_id):
    bill = BillingRecord.query.get_or_404(bill_id)
    policies = _active_policy_for(bill.patient_id)

    if request.method == 'POST':
        if not policies:
            flash('The patient does not have an active insurance policy.', 'danger')
            return redirect(url_for('insurance.create_claim', bill_id=bill_id))

        patient_insurance_id = request.form.get('patient_insurance_id', type=int)
        policy = next(
            (item for item in policies if item.id == patient_insurance_id),
            None,
        )
        if policy is None:
            flash('Please select a valid active insurance policy.', 'danger')
            return redirect(url_for('insurance.create_claim', bill_id=bill_id))

        existing = InsuranceClaim.query.filter_by(
            billing_record_id=bill.id,
            patient_insurance_id=policy.id,
        ).first()
        if existing:
            flash('A claim already exists for this bill and policy.', 'warning')
            return redirect(url_for('insurance.claims'))

        claimed_amount = float(request.form.get('billed_amount', bill.total_amount))
        coverage = max(0.0, min(100.0, policy.insurance.coverage_percentage))
        covered_amount = round(claimed_amount * coverage / 100.0, 2)

        claim = InsuranceClaim(
            claim_number=f"CLM{datetime.utcnow().strftime('%Y%m%d%H%M%S')}",
            billing_record_id=bill.id,
            patient_insurance_id=policy.id,
            status=InsuranceClaimStatus.SUBMITTED.value,
            billed_amount=claimed_amount,
            covered_amount=covered_amount,
            patient_responsibility=round(max(0.0, claimed_amount - covered_amount), 2),
            notes=request.form.get('notes'),
            submitted_at=datetime.utcnow(),
        )
        db.session.add(claim)
        db.session.commit()
        log_audit(
            'Submitted',
            'InsuranceClaim',
            claim.id,
            new_values={
                'claim_number': claim.claim_number,
                'bill_number': bill.bill_number,
                'billed_amount': claimed_amount,
                'covered_amount': covered_amount,
            },
            details='Insurance claim submitted',
        )
        flash('Insurance claim submitted successfully!', 'success')
        return redirect(url_for('insurance.claim_detail', claim_id=claim.id))

    return render_template(
        'insurance/create_claim.html',
        bill=bill,
        policies=policies,
    )


@insurance_bp.route('/claims/<int:claim_id>')
@login_required
@_staff_required
def claim_detail(claim_id):
    claim = InsuranceClaim.query.get_or_404(claim_id)
    return render_template('insurance/claim_detail.html', claim=claim)


@insurance_bp.route('/claims/<int:claim_id>/status', methods=['POST'])
@login_required
@_staff_required
def update_claim_status(claim_id):
    claim = InsuranceClaim.query.get_or_404(claim_id)
    new_status = request.form.get('status')
    old_status = claim.status

    if new_status not in {
        InsuranceClaimStatus.UNDER_REVIEW.value,
        InsuranceClaimStatus.APPROVED.value,
        InsuranceClaimStatus.REJECTED.value,
        InsuranceClaimStatus.PAID.value,
    }:
        flash('Invalid claim status.', 'danger')
        return redirect(url_for('insurance.claim_detail', claim_id=claim_id))

    if new_status in {
        InsuranceClaimStatus.APPROVED.value,
        InsuranceClaimStatus.REJECTED.value,
        InsuranceClaimStatus.PAID.value,
    } and current_user.role != UserRole.ADMIN:
        flash('Only administrators can approve, reject, or mark claims as paid.', 'danger')
        return redirect(url_for('insurance.claim_detail', claim_id=claim_id))

    claim.status = new_status
    claim.insurer_reference = request.form.get('insurer_reference') or claim.insurer_reference
    claim.notes = request.form.get('notes') or claim.notes

    if new_status == InsuranceClaimStatus.APPROVED.value:
        try:
            approved_amount = float(request.form.get('approved_amount', claim.covered_amount))
        except ValueError:
            flash('Approved amount must be a number.', 'danger')
            return redirect(url_for('insurance.claim_detail', claim_id=claim_id))
        claim.approved_amount = max(0.0, approved_amount)
        claim.patient_responsibility = round(
            max(0.0, claim.billed_amount - claim.approved_amount),
            2,
        )
        claim.resolved_at = datetime.utcnow()
    elif new_status == InsuranceClaimStatus.REJECTED.value:
        claim.rejection_reason = request.form.get('rejection_reason')
        claim.approved_amount = 0.0
        claim.patient_responsibility = claim.billed_amount
        claim.resolved_at = datetime.utcnow()
    elif new_status == InsuranceClaimStatus.PAID.value:
        claim.paid_at = datetime.utcnow()
        if not claim.resolved_at:
            claim.resolved_at = datetime.utcnow()

    try:
        db.session.commit()
        log_audit(
            'Updated',
            'InsuranceClaim',
            claim.id,
            old_values={'status': old_status},
            new_values={'status': new_status},
            details=f"Insurance claim {claim.claim_number} status changed",
        )
        flash('Claim status updated successfully!', 'success')
    except Exception as exc:
        db.session.rollback()
        flash(f'Error updating claim: {exc}', 'danger')

    return redirect(url_for('insurance.claim_detail', claim_id=claim_id))


@insurance_bp.route('/policies/create/<int:patient_id>', methods=['GET', 'POST'])
@login_required
@_staff_required
def create_policy(patient_id):
    patient = Patient.query.get_or_404(patient_id)

    if request.method == 'POST':
        insurance_id = request.form.get('insurance_id', type=int)
        policy_number = request.form.get('policy_number')
        member_id = request.form.get('member_id')
        start_date = request.form.get('start_date')
        expiry_date = request.form.get('expiry_date')

        if not all([insurance_id, policy_number, start_date]):
            flash('Insurance, policy number, and start date are required.', 'danger')
            return redirect(url_for('insurance.create_policy', patient_id=patient_id))

        if PatientInsurance.query.filter_by(policy_number=policy_number).first():
            flash('That policy number is already registered.', 'danger')
            return redirect(url_for('insurance.create_policy', patient_id=patient_id))

        try:
            policy = PatientInsurance(
                patient_id=patient.id,
                insurance_id=insurance_id,
                policy_number=policy_number,
                member_id=member_id,
                start_date=datetime.strptime(start_date, '%Y-%m-%d').date(),
                expiry_date=datetime.strptime(expiry_date, '%Y-%m-%d').date() if expiry_date else None,
                is_active=request.form.get('is_active') == 'on',
                notes=request.form.get('notes'),
            )
            db.session.add(policy)
            db.session.commit()
            log_audit(
                'Created',
                'PatientInsurance',
                policy.id,
                new_values={'policy_number': policy_number, 'patient_id': patient.id},
                details='Patient insurance policy registered',
            )
            flash('Insurance policy registered successfully!', 'success')
            return redirect(url_for('receptionist.view_patient', patient_id=patient.id))
        except Exception as exc:
            db.session.rollback()
            flash(f'Error registering policy: {exc}', 'danger')

    insurances = Insurance.query.filter_by(is_active=True).order_by(Insurance.name).all()
    return render_template(
        'insurance/create_policy.html',
        patient=patient,
        insurances=insurances,
    )


@insurance_bp.route('/my-insurance')
@login_required
def my_insurance():
    if current_user.role != UserRole.PATIENT:
        flash('Patient access required.', 'danger')
        return redirect(url_for('main.dashboard'))

    patient = current_user.patient
    if not patient:
        flash('Patient profile not found.', 'danger')
        return redirect(url_for('main.dashboard'))

    policies = PatientInsurance.query.filter_by(patient_id=patient.id).order_by(
        PatientInsurance.created_at.desc()
    ).all()
    claims = InsuranceClaim.query.join(
        PatientInsurance,
        InsuranceClaim.patient_insurance_id == PatientInsurance.id,
    ).filter(PatientInsurance.patient_id == patient.id).order_by(
        InsuranceClaim.created_at.desc()
    ).all()
    return render_template(
        'insurance/my_insurance.html',
        policies=policies,
        claims=claims,
    )
