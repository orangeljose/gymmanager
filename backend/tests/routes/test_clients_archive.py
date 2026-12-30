"""
Tests del archivado de clientes vencidos (+60 días) y su restauración.

Cubre:
- POST /api/clients/archive-expired (dryRun y aplicación, regla de corte,
  salvaguarda de pagos recientes, validaciones y permisos)
- POST /api/clients/<id>/restore
- GET /api/clients?archived=true y exclusión por defecto
- PUT /api/clients/<id> bloqueado para archivados
"""
import os
import sys
import json
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import pytest


def create_mock_service(role='admin', uid='admin-123', business_id='biz-1', branch_id='branch-1'):
    user_data = {
        'uid': uid,
        'email': f'{role}@test.com',
        'name': f'{role.title()} Test',
        'role': role,
        'businessId': None if role == 'super_admin' else business_id,
        'branchId': None if role == 'super_admin' else branch_id,
        'permissions': ['*'] if role == 'super_admin' else ['read_clients', 'write_clients'],
        'isActive': True,
    }
    mock = MagicMock()
    mock.verify_token.return_value = {'uid': uid}
    mock.get_user_by_uid.return_value = user_data
    mock.query_firestore.return_value = []
    mock.get_document.return_value = None
    mock.update_document.return_value = True
    mock.batch_update.return_value = True
    return mock


@pytest.fixture(scope='module', autouse=True)
def reset_singleton():
    from services import firebase_service
    firebase_service.FirebaseService._reset()
    yield
    firebase_service.FirebaseService._reset()


@pytest.fixture(scope='module')
def app():
    mock = create_mock_service(role='super_admin')
    with patch('services.firebase_service.FirebaseService', return_value=mock):
        from app import create_app
        app = create_app()
        app.config['TESTING'] = True
        return app


def _request(app, mock, method, path, body=None, headers=None):
    client = app.test_client()
    with patch('services.firebase_service.FirebaseService', return_value=mock), \
         patch('middleware.auth_middleware.FirebaseService', return_value=mock), \
         patch('routes.clients.FirebaseService', return_value=mock):
        return client.open(
            path,
            method=method,
            json=body if body is not None else None,
            headers=headers or {'Authorization': 'Bearer test-token'},
        )


def _client(cid, name=None, *, end_days_ago=None, archived=False, is_deleted=False, business_id='biz-1'):
    c = {
        'id': cid,
        'name': name or cid,
        'businessId': business_id,
        'branchId': 'branch-1',
        'isActive': True,
        'archived': archived,
        'isDeleted': is_deleted,
    }
    if end_days_ago is not None:
        c['membershipEnd'] = (datetime.now(timezone.utc) - timedelta(days=end_days_ago)).isoformat()
    return c


class TestArchiveExpired:

    def test_dry_run_returns_candidates_without_writing(self, app):
        mock = create_mock_service(role='admin')
        clients = [
            _client('old', 'Cliente Viejo', end_days_ago=90),
            _client('recent', 'Cliente Reciente', end_days_ago=10),
            _client('noend', 'Sin Membresía'),
            _client('deleted', 'Eliminado', end_days_ago=120, is_deleted=True),
            _client('archived', 'Ya Archivado', end_days_ago=120, archived=True),
            _client('recentpayer', 'Pagó Reciente', end_days_ago=90),
        ]
        mock.query_firestore.side_effect = [
            clients,
            [{'id': 'p1', 'clientId': 'recentpayer', 'isDeleted': False}],
        ]

        response = _request(
            app, mock, 'POST', '/api/clients/archive-expired', {'days': 60, 'dryRun': True}
        )

        assert response.status_code == 200
        data = json.loads(response.data)['data']
        assert data['dryRun'] is True
        assert data['count'] == 1
        assert [c['id'] for c in data['clients']] == ['old']
        mock.batch_update.assert_not_called()
        mock.update_document.assert_not_called()

    def test_apply_archives_candidates(self, app):
        mock = create_mock_service(role='admin')
        mock.query_firestore.side_effect = [[_client('old', 'Viejo', end_days_ago=90)], []]

        response = _request(
            app, mock, 'POST', '/api/clients/archive-expired', {'days': 60, 'dryRun': False}
        )

        assert response.status_code == 200
        data = json.loads(response.data)['data']
        assert data['dryRun'] is False
        assert data['count'] == 1
        assert data['archivedIds'] == ['old']
        mock.batch_update.assert_called_once()
        updates = mock.batch_update.call_args[0][0]
        assert len(updates) == 1
        collection, doc_id, payload = updates[0]
        assert (collection, doc_id) == ('clients', 'old')
        assert payload['archived'] is True
        assert payload['archivedBy'] == 'admin-123'
        assert payload['archiveReason'] == 'expired_over_60_days'
        assert payload['archivedAt']

    def test_super_admin_requires_business_id(self, app):
        mock = create_mock_service(role='super_admin')
        response = _request(app, mock, 'POST', '/api/clients/archive-expired', {})
        assert response.status_code == 400

    def test_invalid_days_returns_400(self, app):
        mock = create_mock_service(role='admin')
        response = _request(app, mock, 'POST', '/api/clients/archive-expired', {'days': 0})
        assert response.status_code == 400

    def test_cashier_forbidden(self, app):
        mock = create_mock_service(role='cashier')
        response = _request(app, mock, 'POST', '/api/clients/archive-expired', {})
        assert response.status_code == 403


class TestRestoreClient:

    def test_restore_archived_client(self, app):
        mock = create_mock_service(role='admin')
        mock.get_document.return_value = _client('c1', 'Archivado', end_days_ago=100, archived=True)

        response = _request(app, mock, 'POST', '/api/clients/c1/restore')

        assert response.status_code == 200
        data = json.loads(response.data)['data']
        assert data == {'id': 'c1', 'archived': False}
        mock.update_document.assert_called_once()
        collection, doc_id, payload = mock.update_document.call_args[0]
        assert (collection, doc_id) == ('clients', 'c1')
        assert payload['archived'] is False
        assert payload['archivedAt'] is None
        assert payload['archivedBy'] is None
        assert payload['restoredAt']
        assert payload['restoredBy'] == 'admin-123'

    def test_restore_non_archived_returns_400(self, app):
        mock = create_mock_service(role='admin')
        mock.get_document.return_value = _client('c1', 'Activo')

        response = _request(app, mock, 'POST', '/api/clients/c1/restore')

        assert response.status_code == 400
        mock.update_document.assert_not_called()

    def test_restore_deleted_client_returns_404(self, app):
        mock = create_mock_service(role='admin')
        mock.get_document.return_value = _client('c1', 'Eliminado', is_deleted=True)

        response = _request(app, mock, 'POST', '/api/clients/c1/restore')

        assert response.status_code == 404


class TestListArchivedFilter:

    def test_default_list_excludes_archived(self, app):
        mock = create_mock_service(role='admin')
        mock.query_firestore.return_value = [
            _client('active', 'Activo'),
            _client('archived', 'Archivado', archived=True),
        ]

        response = _request(app, mock, 'GET', '/api/clients?businessId=biz-1')

        assert response.status_code == 200
        ids = [c['id'] for c in json.loads(response.data)['data']]
        assert ids == ['active']

    def test_archived_true_lists_only_archived(self, app):
        mock = create_mock_service(role='admin')
        mock.query_firestore.return_value = [
            _client('active', 'Activo'),
            _client('archived', 'Archivado', archived=True),
        ]

        response = _request(app, mock, 'GET', '/api/clients?businessId=biz-1&archived=true')

        assert response.status_code == 200
        ids = [c['id'] for c in json.loads(response.data)['data']]
        assert ids == ['archived']

    def test_invalid_archived_param_returns_400(self, app):
        mock = create_mock_service(role='admin')
        response = _request(app, mock, 'GET', '/api/clients?archived=quizas')
        assert response.status_code == 400


class TestUpdateArchivedClientBlocked:

    def test_update_archived_returns_400(self, app):
        mock = create_mock_service(role='admin')
        mock.get_document.return_value = _client('c1', 'Archivado', archived=True)

        response = _request(app, mock, 'PUT', '/api/clients/c1', {'name': 'Nuevo Nombre'})

        assert response.status_code == 400
        assert json.loads(response.data)['success'] is False
        mock.update_document.assert_not_called()


class TestPaymentGuardForArchivedClient:

    def test_register_payment_rejects_archived_client(self):
        from services.payment_service import PaymentService

        service = PaymentService.__new__(PaymentService)
        service.firebase_service = MagicMock()
        service.membership_service = MagicMock()
        service.firebase_service.get_document.return_value = {
            'id': 'c1', 'isActive': True, 'archived': True,
        }

        with pytest.raises(ValueError) as exc:
            service.register_payment(
                {'clientId': 'c1', 'amount': 1000, 'membershipPlanId': 'plan-1', 'branchId': 'branch-1'},
                {'uid': 'u1', 'role': 'admin', 'businessId': 'biz-1', 'branchId': 'branch-1'},
            )

        assert 'archivado' in str(exc.value).lower()
        service.firebase_service.create_document.assert_not_called()
