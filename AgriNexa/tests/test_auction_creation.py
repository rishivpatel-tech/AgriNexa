import io
import os
import uuid
import unittest
from datetime import timedelta

from PIL import Image

import app as app_module
from extensions import db
from models import Farmer
from models_marketplace_keep import Auction, Buyer


class AuctionCreationLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = app_module.app
        cls.app.config.update(TESTING=True)

    def setUp(self):
        suffix = str(uuid.uuid4().int)
        self.farmer = Farmer(
            farmer_id=suffix[-12:],
            name='Auction Integration Farmer',
            phone_number='9' + suffix[-9:],
            district='Mehsana',
            total_land_area_hectares=1.0,
            is_verified=True,
        )
        with self.app.app_context():
            db.session.add(self.farmer)
            self.buyer = Buyer(
                email=f'auction-{suffix}@example.test',
                password='test-only',
                buyer_name='Auction Integration Buyer',
                district='Ahmedabad',
                state='Gujarat',
            )
            db.session.add(self.buyer)
            db.session.commit()
            self.farmer_id = self.farmer.id
            self.buyer_id = self.buyer.id
        self.created_auction_ids = []
        self.saved_files = []

    def tearDown(self):
        with self.app.app_context():
            for auction_id in self.created_auction_ids:
                auction = db.session.get(Auction, auction_id)
                if auction:
                    for path in (
                        auction.photo1_path,
                        auction.photo2_path,
                        auction.photo3_path,
                        auction.photo4_path,
                    ):
                        if path:
                            self.saved_files.append(os.path.join(self.app.root_path, path.lstrip('/')))
                    db.session.delete(auction)
            farmer = db.session.get(Farmer, self.farmer_id)
            if farmer:
                db.session.delete(farmer)
            buyer = db.session.get(Buyer, self.buyer_id)
            if buyer:
                db.session.delete(buyer)
            db.session.commit()
        for path in self.saved_files:
            if os.path.isfile(path):
                os.remove(path)

    @staticmethod
    def _image_file():
        stream = io.BytesIO()
        Image.new('RGB', (64, 64), '#5b8c3a').save(stream, format='JPEG')
        stream.seek(0)
        return stream, 'harvest.jpg'

    def _farmer_client(self):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session['farmer_id_verified'] = self.farmer_id
        return client

    @staticmethod
    def _valid_form():
        return {
            'crop_name': 'Mustard',
            'quantity_quintals': '12.5',
            'quality_grade': 'A',
            'base_price': '5100',
            'minimum_bid_increment': '50',
            'duration_hours': '24',
            'location': 'Test Farm',
            'district': 'Mehsana',
            'state': 'Gujarat',
            'description': 'Integration test auction',
            'storage_location': 'Warehouse 1',
        }

    def test_multipart_creation_persists_image_and_broadcasts_to_buyer_room(self):
        buyer_http = self.app.test_client()
        with buyer_http.session_transaction() as session:
            session['buyer_id_verified'] = self.buyer_id
        buyer_socket = app_module.socketio.test_client(
            self.app,
            flask_test_client=buyer_http,
            namespace='/bidding',
        )
        self.assertTrue(buyer_socket.is_connected('/bidding'))
        buyer_socket.get_received('/bidding')

        form = self._valid_form()
        form['photo1'] = self._image_file()
        farmer_http = self._farmer_client()
        response = farmer_http.post(
            '/bidding/farmer/create-auction',
            data=form,
            content_type='multipart/form-data',
            headers={'Accept': 'application/json'},
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        payload = response.get_json()
        self.created_auction_ids.append(payload['auction_id'])

        with self.app.app_context():
            auction = db.session.get(Auction, payload['auction_id'])
            self.assertIsNotNone(auction)
            self.assertEqual(auction.farmer_id, self.farmer_id)
            self.assertEqual(auction.status, 'active')
            self.assertEqual(auction.end_time - auction.start_time, timedelta(hours=24))
            self.assertTrue(auction.photo1_path.endswith('.jpg'))
            self.assertTrue(os.path.isfile(os.path.join(self.app.root_path, auction.photo1_path.lstrip('/'))))

        events = buyer_socket.get_received('/bidding')
        created = [event for event in events if event['name'] == 'new_auction_created']
        self.assertEqual(len(created), 1, events)
        self.assertEqual(created[0]['args'][0]['auction_id'], payload['auction_id'])
        self.assertEqual(created[0]['args'][0]['farmer_name'], 'Auction Integration Farmer')
        self.assertTrue(created[0]['args'][0]['start_time'].endswith('Z'))
        self.assertTrue(created[0]['args'][0]['end_time'].endswith('Z'))

        farmer_dashboard = farmer_http.get('/bidding/farmer/dashboard')
        self.assertEqual(farmer_dashboard.status_code, 200)
        self.assertIn(payload['auction_id'], farmer_dashboard.get_data(as_text=True))
        farmer_feed = farmer_http.get('/bidding/farmer/my-auctions').get_json()['auctions']
        self.assertEqual([item['id'] for item in farmer_feed], [payload['auction_id']])

        buyer_dashboard = buyer_http.get('/bidding/buyer/dashboard')
        self.assertEqual(buyer_dashboard.status_code, 200)
        self.assertIn(payload['auction_id'], buyer_dashboard.get_data(as_text=True))

        buyer_feed_response = buyer_http.get(
            '/bidding/buyer/auctions/api',
            query_string={
                'crop': 'mustard',
                'district': 'gujarat',
                'min_price': '5000',
                'max_price': '6000',
            },
        )
        self.assertEqual(buyer_feed_response.status_code, 200)
        buyer_feed = buyer_feed_response.get_json()['auctions']
        self.assertEqual([item['id'] for item in buyer_feed], [payload['auction_id']])
        self.assertTrue(buyer_feed[0]['photo1_path'].endswith('.jpg'))

        bid_response = buyer_http.post(
            f"/bidding/buyer/auction/{payload['auction_id']}/place-bid",
            json={'bid_price': 5200},
        )
        self.assertEqual(bid_response.status_code, 201, bid_response.get_data(as_text=True))
        visible_after_bid = buyer_http.get('/bidding/buyer/auctions/api').get_json()['auctions']
        self.assertIn(payload['auction_id'], [item['id'] for item in visible_after_bid])
        buyer_socket.disconnect(namespace='/bidding')

    def test_invalid_primary_image_is_rejected_without_persistence(self):
        form = self._valid_form()
        form['photo1'] = (io.BytesIO(b'not-an-image'), 'harvest.jpg')
        response = self._farmer_client().post(
            '/bidding/farmer/create-auction',
            data=form,
            content_type='multipart/form-data',
            headers={'Accept': 'application/json'},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('valid image', response.get_json()['error'])
        with self.app.app_context():
            created = Auction.query.filter_by(
                farmer_id=self.farmer_id,
                description='Integration test auction',
            ).count()
            self.assertEqual(created, 0)

    def test_tomato_creation_is_accepted(self):
        form = self._valid_form()
        form.update({
            'crop_name': 'Tomato',
            'description': 'Tomato auction regression test',
            'photo1': self._image_file(),
        })
        response = self._farmer_client().post(
            '/bidding/farmer/create-auction',
            data=form,
            content_type='multipart/form-data',
            headers={'Accept': 'application/json'},
        )
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        payload = response.get_json()
        self.created_auction_ids.append(payload['auction_id'])

        with self.app.app_context():
            auction = db.session.get(Auction, payload['auction_id'])
            self.assertIsNotNone(auction)
            self.assertEqual(auction.crop_name, 'Tomato')

    def test_expired_farmer_session_returns_json_401(self):
        response = self.app.test_client().post(
            '/bidding/farmer/create-auction',
            data={},
            content_type='multipart/form-data',
            headers={'Accept': 'application/json'},
        )
        self.assertEqual(response.status_code, 401)
        self.assertIn('session expired', response.get_json()['error'])


if __name__ == '__main__':
    unittest.main()
