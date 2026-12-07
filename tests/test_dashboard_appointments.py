import unittest
from datetime import datetime, time, timedelta

from app import create_app
from app.models import Appointment, db, Doctor, Patient, User, UserRole


class DashboardAppointmentsTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app('testing')
        self.app.config['TESTING'] = True
        self.client = self.app.test_client()

        with self.app.app_context():
            db.drop_all()
            db.create_all()

            admin = User(
                username='admin',
                email='admin@example.com',
                password_hash='test-hash',
                role=UserRole.ADMIN,
            )
            patient_user = User(
                username='patient',
                email='patient@example.com',
                password_hash='test-hash',
                first_name='Today',
                last_name='Patient',
                role=UserRole.PATIENT,
            )
            doctor_user = User(
                username='doctor',
                email='doctor@example.com',
                password_hash='test-hash',
                first_name='Today',
                last_name='Doctor',
                role=UserRole.DOCTOR,
            )
            receptionist = User(
                username='receptionist',
                email='receptionist@example.com',
                password_hash='test-hash',
                role=UserRole.RECEPTIONIST,
            )
            db.session.add_all([admin, patient_user, doctor_user, receptionist])
            db.session.flush()

            patient = Patient(user_id=patient_user.id, patient_id='PAT00001')
            doctor = Doctor(
                user_id=doctor_user.id,
                doctor_id='DOC00001',
                specialization='General Medicine',
            )
            db.session.add_all([patient, doctor])
            db.session.flush()

            future_date = (datetime.now() + timedelta(days=5)).date()
            db.session.add_all([
                Appointment(
                    patient_id=patient.id,
                    doctor_id=doctor.id,
                    appointment_date=datetime.combine(
                        future_date, time(10, 30)
                    ),
                    status='scheduled',
                ),
                Appointment(
                    patient_id=patient.id,
                    doctor_id=doctor.id,
                    appointment_date=datetime.combine(
                        future_date + timedelta(days=1), time(10, 30)
                    ),
                    status='completed',
                ),
            ])
            db.session.commit()
            self.admin_id = admin.id
            self.receptionist_id = receptionist.id

        with self.client.session_transaction() as session:
            session['_user_id'] = str(self.admin_id)
            session['_fresh'] = True

        self.appointment_date = future_date.strftime('%b %d, %Y')

    def test_admin_dashboard_shows_upcoming_appointment_date(self):
        response = self.client.get('/admin/dashboard')

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Upcoming Appointments (1)', response.data)
        self.assertIn(b'Today Patient', response.data)
        self.assertIn(b'Today Doctor', response.data)
        self.assertIn(self.appointment_date.encode(), response.data)

    def test_receptionist_dashboard_shows_upcoming_appointment_date(self):
        with self.client.session_transaction() as session:
            session['_user_id'] = str(self.receptionist_id)

        response = self.client.get('/receptionist/dashboard')

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Upcoming Appointments (1)', response.data)
        self.assertIn(self.appointment_date.encode(), response.data)


if __name__ == '__main__':
    unittest.main()
