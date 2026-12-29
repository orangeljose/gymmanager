"""
Tests de GET /api/clients: búsqueda por cédula (documentId).
"""
import pytest
from unittest.mock import MagicMock, patch


@pytest.fixture(scope='module', autouse=True)
def reset_singleton():
    from services import firebase_service
    firebase_service.FirebaseService._reset()
    yield
    firebase_service.FirebaseService._reset()


def create_mock_service(role='admin', business_id='biz-1', branch_id='branch-1'):
    user_data = {
        'uid': 'user-1',
        'email': f'{role}@test.com',
        'name': 'Test User',
        'role': role,
        'businessId': None if role == 'super_admin' else business_id,
        'branchId': None if role == 'super_admin' else branch_id,
        'permissions': ['*'] if role == 'super_admin' else [],
        'isActive': True,
    }
    mock = MagicMock()
    mock.verify_token.return_value = {'uid': 'user-1'}
    mock.get_user_by_uid.return_value = user_data
    mock.query_firestore.return_value = []
    return mock


def _clients():
    return [
        {
            'id': 'c1',
            'name': 'Ana Pérez',
            'documentId': 'V-12345678',
            'email': 'ana@x.com',
            'phone': '111',
            'businessId': 'biz-1',
            'isDeleted': False,
        },
        {
            'id': 'c2',
            'name': 'Luis Gómez',
            'documentId': 'V-99999999',
            'email': 'luis@x.com',
            'phone': '222',
            'businessId': 'biz-1',
            'isDeleted': False,
        },
    ]


def _get(mock, query):
    with patch('services.firebase_service.FirebaseService', return_value=mock), \
         patch('middleware.auth_middleware.FirebaseService', return_value=mock), \
         patch('routes.clients.FirebaseService', return_value=mock):
        from app import create_app
        app = create_app()
        app.config['TESTING'] = True
        client = app.test_client()
        return client.get(
            f'/api/clients?{query}',
            headers={'Authorization': 'Bearer test-token'},
        )


class TestClientsSearch:

    def test_search_by_document_id(self):
        mock = create_mock_service()
        mock.query_firestore.return_value = _clients()

        response = _get(mock, 'businessId=biz-1&search=12345678')

        assert response.status_code == 200
        ids = [c['id'] for c in response.get_json()['data']]
        assert ids == ['c1']

    def test_search_by_document_id_is_case_insensitive(self):
        mock = create_mock_service()
        mock.query_firestore.return_value = _clients()

        response = _get(mock, 'businessId=biz-1&search=v-9999')

        assert response.status_code == 200
        ids = [c['id'] for c in response.get_json()['data']]
        assert ids == ['c2']

    def test_search_still_matches_name(self):
        mock = create_mock_service()
        mock.query_firestore.return_value = _clients()

        response = _get(mock, 'businessId=biz-1&search=ana')

        assert response.status_code == 200
        ids = [c['id'] for c in response.get_json()['data']]
        assert ids == ['c1']
