import io
import os
import uuid
import unittest
from unittest.mock import patch

from PIL import Image

import app as app_module
from extensions import db
from models import Farmer, FieldInspection


class FieldIntelligenceLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = app_module.app
        cls.app.config.update(TESTING=True)

    def setUp(self):
        suffix = str(uuid.uuid4().int)
        with self.app.app_context():
            farmer = Farmer(farmer_id=suffix[-12:], name='Field Test Farmer', phone_number='8' + suffix[-9:], district='Mehsana', total_land_area_hectares=1, is_verified=True)
            db.session.add(farmer)
            db.session.commit()
            self.farmer_id = farmer.id
        self.saved_path = None
        self.client = self.app.test_client()
        with self.client.session_transaction() as user_session:
            user_session['farmer_id_verified'] = self.farmer_id
            user_session['lang'] = 'en'

    def tearDown(self):
        with self.app.app_context():
            rows = FieldInspection.query.filter_by(farmer_id=self.farmer_id).all()
            for row in rows:
                self.saved_path = os.path.join(self.app.static_folder, row.photo_path)
                db.session.delete(row)
            farmer = db.session.get(Farmer, self.farmer_id)
            if farmer:
                db.session.delete(farmer)
            db.session.commit()
        if self.saved_path and os.path.isfile(self.saved_path):
            os.remove(self.saved_path)

    @staticmethod
    def image_file():
        stream = io.BytesIO()
        Image.new('RGB', (48, 48), '#779b43').save(stream, 'PNG')
        stream.seek(0)
        return stream, 'mustard-leaf.png'

    def test_analysis_persists_and_propagates_context(self):
        page = self.client.get('/farmer/field-intelligence')
        self.assertEqual(page.status_code, 200)
        page_html = page.get_data(as_text=True)
        self.assertIn('Smart Field Intelligence', page_html)
        self.assertIn('Download Inspection Report', page_html)
        self.assertIn('Highlight Damage Areas', page_html)
        self.assertIn('Simulate Net Profit Impact', page_html)
        self.assertIn('NMEO-OP', page_html)
        self.assertIn('/weather/api/forecast', page_html)
        response = self.client.post('/farmer/field-intelligence/analyze', data={'crop_name': 'Mustard', 'field_section': 'North Plot A', 'inspection_date': '2026-09-06', 'crop_photo': self.image_file()}, content_type='multipart/form-data')
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        diagnosis = response.get_json()['diagnosis']
        self.assertEqual(diagnosis['crop_name'], 'Mustard')
        self.assertIn('severity_pct', diagnosis)
        self.assertTrue(os.path.isfile(os.path.join(self.app.static_folder, diagnosis['photo_path'])))

        history = self.client.get('/farmer/field-intelligence/history').get_json()['inspections']
        self.assertEqual(history[0]['field_section'], 'North Plot A')
        economics = self.client.get('/crop-economics/api/cultivation-data?crop=mustard').get_json()
        self.assertEqual(economics['field_diagnosis']['id'], diagnosis['id'])
        greeting = self.client.post('/api/chat', json={'input_text': '', 'language': 'en'}).get_json()
        self.assertIn(diagnosis['disease_name'], greeting['text'])
        self.assertEqual(greeting['field_diagnosis']['id'], diagnosis['id'])

        class SimulatorStub:
            @staticmethod
            def simulate_profit_30days(**_kwargs):
                return {'status': 'success', 'revenue': {'total_30days': 100000}, 'cost': {'total_30days': 30000}, 'profit': {'total_30days': 70000, 'margin_percent': 70, 'daily_average': 2333.33}, 'financial': {'roi_percent': 233.3, 'breakeven_days': 12}, 'price': {'average_forecast': 5700, 'current': 5650, 'minimum': 5500, 'maximum': 5900, 'trend': 'Stable'}, 'forecast_period_days': 30}

        with patch('routes.profit_simulator.ML_AVAILABLE', True), patch('routes.profit_simulator.simulator', SimulatorStub()):
            profit = self.client.post('/profit/api/simulate', json={'market': 'Delhi', 'commodity': 'Mustard', 'area_in_acres': 1, 'harvest_month': 'October', 'custom_cost_per_acre': 30000, 'field_projected_yield_qtl': 14.53, 'field_treatment_cost': 1638})
        self.assertEqual(profit.status_code, 200, profit.get_data(as_text=True))
        impact = profit.get_json()['field_impact']
        self.assertEqual(impact['disease_name'], diagnosis['disease_name'])
        self.assertIn('without_treatment', impact)
        self.assertIn('with_treatment', impact)
        self.assertEqual(impact['with_treatment']['yield_qtl'], 14.53)
        self.assertEqual(impact['with_treatment']['treatment_cost'], 1638)


if __name__ == '__main__':
    unittest.main()
