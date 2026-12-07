import sys
from pathlib import Path
from datetime import datetime, timedelta

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app
from app.models import (
    Appointment,
    Patient,
    PatientAllergy,
    User,
    UserRole,
    VitalSign,
    Doctor,
    db,
)


def test_structured_clinical_models_and_vitals_route():
    app = create_app('testing')

    with app.app_context():
        db.create_all()

        patient_user = User(
            username='clinical_patient',
            email='clinical_patient@example.com',
            first_name='Case',
            last_name='Patient',
            role=UserRole.PATIENT,
        )
        patient_user.set_password('secret123')

        doctor_user = User(
            username='clinical_doctor',
            email='clinical_doctor@example.com',
            first_name='Case',
            last_name='Doctor',
            role=UserRole.DOCTOR,
        )
        doctor_user.set_password('secret123')

        db.session.add_all([patient_user, doctor_user])
        db.session.flush()

        patient = Patient(user_id=patient_user.id, patient_id='PAT-CLINICAL')
        doctor = Doctor(
            user_id=doctor_user.id,
            doctor_id='DOC-CLINICAL',
            specialization='Internal Medicine',
        )
        db.session.add_all([patient, doctor])
        db.session.flush()

        appointment = Appointment(
            patient_id=patient.id,
            doctor_id=doctor.id,
            appointment_date=datetime.now() + timedelta(days=1),
            status='completed',
            reason='Clinical vitals check',
        )
        db.session.add(appointment)
        db.session.add(PatientAllergy(
            patient_id=patient.id,
            allergen='Penicillin',
            reaction='Rash',
            severity='moderate',
        ))
        db.session.commit()

        with app.test_client() as client:
            login = client.post('/auth/login', data={
                'username': 'clinical_doctor',
                'password': 'secret123',
            })
            assert login.status_code in (200, 302)

            response = client.post(
                f'/doctor/patient/{patient.id}/vitals',
                data={
                    'temperature_c': '36.8',
                    'pulse_bpm': '72',
                    'respiratory_rate': '16',
                    'systolic_bp': '118',
                    'diastolic_bp': '76',
                    'oxygen_saturation': '98',
                    'height_cm': '170',
                    'weight_kg': '70',
                    'notes': 'Routine check',
                },
            )
            assert response.status_code == 302

        saved = VitalSign.query.filter_by(patient_id=patient.id).first()
        assert saved is not None
        assert saved.pulse_bpm == 72
        assert saved.recorded_by_id == doctor_user.id
        assert PatientAllergy.query.filter_by(patient_id=patient.id).count() == 1
