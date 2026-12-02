import importlib
import os
import sys
import unittest


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

os.environ['FLASK_ENV'] = 'testing'
os.environ['DATABASE_URL'] = 'sqlite:///:memory:'
os.environ['SECRET_KEY'] = 'test-secret-key'

app_module = importlib.import_module('app')
app = app_module.app
db = app_module.db


class TelhanSathiSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config.update(TESTING=True)
        with app.app_context():
            db.create_all()

    def setUp(self):
        self.client = app.test_client()

    def test_public_entry_points_and_assets(self):
        for path in ('/', '/login', '/buyer/login', '/admin/login', '/ping'):
            response = self.client.get(path)
            self.assertLess(response.status_code, 500, path)

        for path in (
            '/static/img/agri_logo.jpg', '/static/img/1.png', '/static/img/2.jpg',
            '/static/img/3.png', '/static/img/4.png', '/static/manifest.webmanifest',
            '/service-worker.js', '/static/offline.html'
        ):
            response = self.client.get(path)
            try:
                self.assertEqual(response.status_code, 200, path)
            finally:
                response.close()

    def test_dashboard_contains_accessible_four_slide_carousel(self):
        with self.client.session_transaction() as session:
            session['farmer_id_verified'] = 'judge-demo-user'
        response = self.client.get('/dashboard')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertEqual(html.count('data-carousel-slide='), 4)
        self.assertIn('dashboard-carousel-status', html)
        self.assertIn('img/agri_logo.jpg', html)

    def test_sensitive_maintenance_endpoints_are_guarded(self):
        self.assertEqual(self.client.post('/api/init-db').status_code, 403)
        self.assertEqual(self.client.post('/notifications/api/send', json={}).status_code, 403)
        self.assertEqual(self.client.post('/redemption/api/add-coins', json={'amount': 500}).status_code, 403)
        self.assertEqual(self.client.post('/field-monitoring/api/reset').status_code, 403)
        self.assertEqual(self.client.get('/admin/api/schemes/list').status_code, 302)
        self.assertEqual(self.client.get('/admin/subsidies').status_code, 302)

    def test_bidding_socket_rejects_anonymous_clients(self):
        anonymous = app_module.socketio.test_client(app, namespace='/bidding')
        self.assertFalse(anonymous.is_connected('/bidding'))

        with self.client.session_transaction() as session:
            session['farmer_id_verified'] = 'judge-demo-user'
        authenticated = app_module.socketio.test_client(
            app,
            flask_test_client=self.client,
            namespace='/bidding'
        )
        self.assertTrue(authenticated.is_connected('/bidding'))
        authenticated.disconnect(namespace='/bidding')

    def test_legacy_minimum_price_route_is_registered(self):
        rules = {rule.rule for rule in app.url_map.iter_rules()}
        self.assertIn('/bidding/farmer/auction/<auction_id>/update-price', rules)
        self.assertIn('/bidding/farmer/auction/<auction_id>/update-minimum', rules)

    def test_security_headers_are_present(self):
        response = self.client.get('/ping')
        self.assertEqual(response.headers.get('X-Content-Type-Options'), 'nosniff')
        self.assertEqual(response.headers.get('X-Frame-Options'), 'SAMEORIGIN')


if __name__ == '__main__':
    unittest.main()
