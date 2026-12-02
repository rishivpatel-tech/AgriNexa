import uuid
import unittest

import app as app_module
from extensions import db
from models import Farmer, Notification
from models_marketplace_keep import Buyer, Chat, ChatMessage, ChatNotification


class ChatLifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = app_module.app
        cls.app.config.update(TESTING=True)

    def setUp(self):
        suffix = str(uuid.uuid4().int)
        with self.app.app_context():
            farmer = Farmer(
                farmer_id=suffix[-12:], name='Chat Test Farmer',
                phone_number='7' + suffix[-9:], district='Mehsana',
                total_land_area_hectares=1, is_verified=True,
            )
            buyer = Buyer(
                email=f'chat-{suffix}@example.test', password='test-only',
                buyer_name='Chat Test Buyer', district='Ahmedabad',
            )
            db.session.add_all([farmer, buyer])
            db.session.flush()
            chat = Chat(
                buyer_id=buyer.id, farmer_id=farmer.id,
                crop_name='Mustard', is_active=True,
            )
            db.session.add(chat)
            db.session.commit()
            self.farmer_id, self.buyer_id, self.chat_id = farmer.id, buyer.id, chat.id

        self.farmer_http = self.app.test_client()
        with self.farmer_http.session_transaction() as user_session:
            user_session['farmer_id_verified'] = self.farmer_id
        self.buyer_http = self.app.test_client()
        with self.buyer_http.session_transaction() as user_session:
            user_session['buyer_id_verified'] = self.buyer_id

    def tearDown(self):
        with self.app.app_context():
            Notification.query.filter_by(farmer_id=self.farmer_id, related_type='chat').delete()
            ChatNotification.query.filter_by(chat_id=self.chat_id).delete()
            ChatMessage.query.filter_by(chat_id=self.chat_id).delete()
            chat = db.session.get(Chat, self.chat_id)
            if chat:
                db.session.delete(chat)
            farmer = db.session.get(Farmer, self.farmer_id)
            buyer = db.session.get(Buyer, self.buyer_id)
            if farmer:
                db.session.delete(farmer)
            if buyer:
                db.session.delete(buyer)
            db.session.commit()

    def test_bidirectional_notifications_reads_and_owner_delete(self):
        buyer_socket = app_module.socketio.test_client(
            self.app, flask_test_client=self.buyer_http, namespace='/bidding'
        )
        farmer_socket = app_module.socketio.test_client(
            self.app, flask_test_client=self.farmer_http, namespace='/bidding'
        )
        buyer_socket.get_received('/bidding')
        farmer_socket.get_received('/bidding')

        farmer_page = self.farmer_http.get('/chats').get_data(as_text=True)
        buyer_page = self.buyer_http.get('/buyer/dashboard').get_data(as_text=True)
        self.assertIn('message-delete-btn', farmer_page)
        self.assertIn('buyer-message-delete', buyer_page)
        self.assertIn('buyerNotificationBadge', buyer_page)
        farmer_send = self.farmer_http.post(
            f'/bidding/farmer/chat/{self.chat_id}/send',
            json={'message': 'Please review this mustard lot today.'},
        )
        self.assertEqual(farmer_send.status_code, 201, farmer_send.get_data(as_text=True))
        farmer_message = farmer_send.get_json()
        self.assertEqual(farmer_message['sender_type'], 'farmer')

        with self.app.app_context():
            buyer_notice = ChatNotification.query.filter_by(
                chat_id=self.chat_id, recipient_id=self.buyer_id
            ).one()
            self.assertEqual(buyer_notice.title, 'New Message from Farmer')
            self.assertEqual(buyer_notice.action_link, f'/buyer/dashboard?open_chat={self.chat_id}')
            self.assertIn('Chat Test Farmer:', buyer_notice.message)
            self.assertIn('(Crop: Mustard)', buyer_notice.message)

        socket_events = buyer_socket.get_received('/bidding')
        self.assertEqual(len([e for e in socket_events if e['name'] == 'chat_notification']), 1)
        stats = self.buyer_http.get('/bidding/buyer/dashboard/stats').get_json()
        self.assertEqual(stats['unread_notifications'], 1)

        buyer_messages = self.buyer_http.get(
            f'/bidding/buyer/chat/{self.chat_id}/messages'
        ).get_json()
        self.assertEqual(buyer_messages['messages'][0]['sender_type'], 'farmer')
        self.assertEqual(buyer_messages['unread_notification_count'], 0)

        buyer_send = self.buyer_http.post(
            f'/bidding/buyer/chat/{self.chat_id}/send',
            json={'message': 'I have checked the quality photos.'},
        )
        self.assertEqual(buyer_send.status_code, 201, buyer_send.get_data(as_text=True))
        buyer_message = buyer_send.get_json()
        self.assertEqual(buyer_message['sender_type'], 'buyer')
        farmer_events = farmer_socket.get_received('/bidding')
        self.assertEqual(len([e for e in farmer_events if e['name'] == 'chat_notification']), 1)

        with self.app.app_context():
            farmer_notice = Notification.query.filter_by(
                farmer_id=self.farmer_id, notification_type='chat', related_id=self.chat_id
            ).one()
            self.assertEqual(farmer_notice.title, 'New Message from Buyer')
            self.assertEqual(farmer_notice.action_link, f'/chats?open_chat={self.chat_id}')

        denied = self.buyer_http.post(
            f"/chats/message/{farmer_message['message_id']}/delete"
        )
        self.assertEqual(denied.status_code, 403)
        deleted = self.farmer_http.post(
            f"/chats/message/{farmer_message['message_id']}/delete"
        )
        self.assertEqual(deleted.status_code, 200, deleted.get_data(as_text=True))
        delete_events = buyer_socket.get_received('/bidding')
        self.assertEqual(len([e for e in delete_events if e['name'] == 'chat_message_deleted']), 1)
        with self.app.app_context():
            self.assertIsNone(db.session.get(ChatMessage, farmer_message['message_id']))

        farmer_messages = self.farmer_http.get(
            f'/bidding/farmer/chat/{self.chat_id}/messages'
        ).get_json()
        self.assertEqual([m['sender_type'] for m in farmer_messages['messages']], ['buyer'])
        with self.app.app_context():
            self.assertEqual(Notification.query.filter_by(
                farmer_id=self.farmer_id, notification_type='chat', is_read=False
            ).count(), 0)
        buyer_socket.disconnect(namespace='/bidding')
        farmer_socket.disconnect(namespace='/bidding')


if __name__ == '__main__':
    unittest.main()
