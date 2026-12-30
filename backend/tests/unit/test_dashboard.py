"""
Tests para GET /api/reports/dashboard

Patrón: reset singleton → create fresh mock → patch → test.
"""
import pytest
import json
from unittest.mock import patch, MagicMock
from datetime import datetime, timedelta

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


# ============================================================================
# FACTORY - Crea mocks frescos
# ============================================================================

def create_mock_service(role='super_admin', uid='admin-123', business_id='biz-1'):
    """Factory para crear mocks de FirebaseService"""
    user_data = {
        'uid': uid,
        'email': f'{role}@test.com',
        'name': f'{role.title()} Test',
        'role': role,
        'businessId': business_id,
        'branchId': None if role == 'super_admin' else 'branch-1',
        'permissions': ['*'] if role == 'super_admin' else ['read_clients', 'write_payments'],
        'isActive': True
    }

    mock = MagicMock()
    mock.verify_token.return_value = {'uid': uid}
    mock.get_user_by_uid.return_value = user_data
    mock.query_firestore.return_value = []
    mock.get_document.return_value = None
    mock.create_document.return_value = {'id': 'new-doc-id', 'isActive': True}
    mock.update_document.return_value = True
    return mock


# ============================================================================
# HELPERS - Crean datos de muestra
# ============================================================================

def make_client(client_id, name, is_active=True, membership_end=None, business_id='biz-1', branch_id='branch-1', is_deleted=None, created_at=None):
    """Factory para crear datos de cliente de muestra"""
    client = {
        'id': client_id,
        'name': name,
        'isActive': is_active,
        'membershipEnd': membership_end or _future_days(30),
        'businessId': business_id,
        'branchId': branch_id,
        'email': f'{client_id}@test.com',
        'status': 'active' if is_active else 'expired',
    }
    if created_at is not None:
        client['createdAt'] = created_at
    # is_deleted=None -> campo ausente (cliente legacy, tratado como no eliminado)
    if is_deleted is not None:
        client['isDeleted'] = is_deleted
    return client


def make_payment(client_id, client_name, amount, created_at=None, business_id='biz-1', branch_id='branch-1'):
    """Factory para crear datos de pago de muestra"""
    return {
        'id': f'pay-{client_id}',
        'clientId': client_id,
        'clientName': client_name,
        'amount': amount,
        'createdAt': created_at or datetime.now(),
        'businessId': business_id,
        'branchId': branch_id,
    }


def _future_days(n):
    return (datetime.now() + timedelta(days=n)).isoformat()


def _past_days(n):
    return (datetime.now() - timedelta(days=n)).isoformat()


# ============================================================================
# FIXTURES
# ============================================================================

@pytest.fixture(scope='module', autouse=True)
def reset_singleton():
    """Resetea singleton antes de cada archivo de test"""
    from services import firebase_service
    firebase_service.FirebaseService._reset()
    yield
    firebase_service.FirebaseService._reset()


# Mock activo del test en curso. Los call-sites se resuelven dinámicamente
# para evitar que el primer test "binde" el módulo routes.reports a su mock
# (causa de los StopIteration por orden de ejecución).
_active_mock = {'service': None}


@pytest.fixture(scope='module', autouse=True)
def patch_firebase_call_sites():
    def _get_service(*args, **kwargs):
        return _active_mock['service']

    with patch('routes.reports.FirebaseService', side_effect=_get_service), \
         patch('middleware.auth_middleware.FirebaseService', side_effect=_get_service):
        yield


@pytest.fixture
def auth_header():
    return {'Authorization': 'Bearer test-token'}


def _make_client(mock):
    """Crea un Flask test client con mock injectado."""
    _active_mock['service'] = mock
    with patch('services.firebase_service.FirebaseService', return_value=mock):
        from app import create_app
        app = create_app()
        app.config['TESTING'] = True
        return app.test_client()


def _dashboard_with(mock):
    """
    Helper DETERMINISTA para los tests de exclusión de eliminados.

    A diferencia de _make_client (que hace la request fuera del patch y depende
    de bindings de módulo), aquí la request se ejecuta DENTRO de los patches de
    los call-sites para que el test use su propio mock sin importar el orden.
    También se parchea el atributo de módulo para que create_app() no inicie
    Firebase real (initialize_app doble rompería el proceso).
    """
    with patch('services.firebase_service.FirebaseService', return_value=mock), \
         patch('middleware.auth_middleware.FirebaseService', return_value=mock), \
         patch('routes.reports.FirebaseService', return_value=mock):
        from app import create_app
        app = create_app()
        app.config['TESTING'] = True
        client = app.test_client()
        return client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})


# ============================================================================
# TESTS
# ============================================================================

class TestDashboardStructure:
    """Verifica que el dashboard devuelva los 7 campos requeridos"""

    def test_dashboard_returns_all_seven_fields(self):
        """GET /api/reports/dashboard devuelve los 7 campos"""
        mock = create_mock_service()

        # query_firestore llamado 2 veces: clients (primero) y payments (segundo)
        mock.query_firestore.side_effect = [
            [],  # clients
            [],  # payments
        ]

        client = _make_client(mock)
        response = client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})

        assert response.status_code == 200
        data = json.loads(response.data)
        assert data['success'] is True

        dashboard = data['data']
        assert 'activeClients' in dashboard
        assert 'todayIncome' in dashboard
        assert 'overdueClients' in dashboard
        assert 'expiringThisWeek' in dashboard
        assert 'incomeChart' in dashboard
        assert 'topPayingClients' in dashboard
        assert 'retentionRate' in dashboard

        # incomeChart debe tener 30 días
        assert len(dashboard['incomeChart']) == 30


class TestActiveClientsCount:
    """Verifica el conteo de clientes activos"""

    def test_counts_only_active_clients(self):
        """Solo clientes con isActive=True se cuentan como activos"""
        now = datetime.now()

        clients = [
            make_client('c1', 'Activo Juan', is_active=True, membership_end=_future_days(30)),
            make_client('c2', 'Activa Maria', is_active=True, membership_end=_future_days(15)),
            make_client('c3', 'Inactivo Pedro', is_active=False, membership_end=_past_days(5)),
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            clients,  # clients query
            [],       # payments query
        ]

        client = _make_client(mock)
        response = client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})

        data = json.loads(response.data)
        assert data['data']['activeClients'] == 2

    def test_zero_active_clients_when_all_inactive(self):
        """Todos los clientes inactivos → activeClients=0"""
        clients = [
            make_client('c1', 'Inactivo 1', is_active=False, membership_end=_future_days(30)),
            make_client('c2', 'Inactivo 2', is_active=False, membership_end=_past_days(5)),
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            clients,  # clients
            [],       # payments
        ]

        client = _make_client(mock)
        response = client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})

        data = json.loads(response.data)
        assert data['data']['activeClients'] == 0


class TestOverdueClientsCount:
    """Verifica el conteo de clientes morosos"""

    def test_counts_clients_with_expired_membership(self):
        """Clientes con membershipEnd en el pasado se cuentan como morosos"""
        clients = [
            make_client('c1', 'Vencido Carlos', is_active=True, membership_end=_past_days(10)),
            make_client('c2', 'Activa Ana', is_active=True, membership_end=_future_days(15)),
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            clients,  # clients
            [],       # payments
        ]

        client = _make_client(mock)
        response = client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})

        data = json.loads(response.data)
        assert data['data']['overdueClients'] == 1

    def test_zero_overdue_when_all_current(self):
        """Todos los clientes están al día → overdueClients=0"""
        clients = [
            make_client('c1', 'Al día 1', is_active=True, membership_end=_future_days(30)),
            make_client('c2', 'Al día 2', is_active=True, membership_end=_future_days(15)),
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            clients,  # clients
            [],       # payments
        ]

        client = _make_client(mock)
        response = client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})

        data = json.loads(response.data)
        assert data['data']['overdueClients'] == 0

    def test_inactive_clients_not_counted_as_overdue(self):
        """Clientes inactivos vencidos NO cuentan como morosos"""
        clients = [
            make_client('c1', 'Inactivo vencido', is_active=False, membership_end=_past_days(10)),
            make_client('c2', 'Activo al día', is_active=True, membership_end=_future_days(15)),
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            clients,  # clients
            [],       # payments
        ]

        client = _make_client(mock)
        response = client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})

        data = json.loads(response.data)
        assert data['data']['overdueClients'] == 0


class TestTodayIncome:
    """Verifica el cálculo de ingresos del día actual"""

    def test_sums_today_payments(self):
        """Suma de pagos creados hoy"""
        now = datetime.now()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        today_morning = today_start.replace(hour=10, minute=0)

        payments = [
            make_payment('c1', 'Juan', 35000, created_at=today_morning),
            make_payment('c2', 'Maria', 50000, created_at=today_morning),
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            [],       # clients
            payments, # payments
        ]

        client = _make_client(mock)
        response = client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})

        data = json.loads(response.data)
        assert data['data']['todayIncome'] == 85000

    def test_excludes_past_payments_from_today_income(self):
        """Pagos de días anteriores NO cuentan para todayIncome"""
        now = datetime.now()
        yesterday = now - timedelta(days=1)

        payments = [
            make_payment('c1', 'Juan', 35000, created_at=yesterday),
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            [],       # clients
            payments, # payments
        ]

        client = _make_client(mock)
        response = client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})

        data = json.loads(response.data)
        assert data['data']['todayIncome'] == 0


class TestEmptyData:
    """Verifica manejo de estados vacíos"""

    def test_empty_dashboard_with_no_clients_no_payments(self):
        """Dashboard con 0 clientes y 0 pagos devuelve ceros"""
        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            [],  # clients
            [],  # payments
        ]

        client = _make_client(mock)
        response = client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})

        assert response.status_code == 200
        data = json.loads(response.data)
        d = data['data']

        assert d['activeClients'] == 0
        assert d['todayIncome'] == 0
        assert d['overdueClients'] == 0
        assert d['expiringThisWeek'] == 0
        assert d['retentionRate'] == 0.0
        assert len(d['incomeChart']) == 30
        assert all(p['amount'] == 0 for p in d['incomeChart'])
        assert d['topPayingClients'] == []

    def test_retention_rate_with_no_clients(self):
        """Tasa de retención con 0 clientes totales es 0.0"""
        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            [],  # clients
            [],  # payments
        ]

        client = _make_client(mock)
        response = client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})

        data = json.loads(response.data)
        assert data['data']['retentionRate'] == 0.0


class TestExpiringThisWeek:
    """Verifica el conteo de clientes que vencen esta semana"""

    def test_counts_expiring_within_7_days(self):
        """Clientes activos con membershipEnd en [hoy, hoy+7]"""
        # El dashboard compara contra utcnow(); el test debe usar el mismo reloj.
        # c1 lleva un pequeño offset para no caer justo en el borde (end < now).
        now = datetime.utcnow()
        clients = [
            make_client('c1', 'Vence hoy', is_active=True,
                       membership_end=(now + timedelta(minutes=5)).isoformat()),
            make_client('c2', 'Vence en 3 días', is_active=True,
                       membership_end=(now + timedelta(days=3)).isoformat()),
            make_client('c3', 'Vence en 7 días', is_active=True,
                       membership_end=(now + timedelta(days=7)).isoformat()),
            make_client('c4', 'Vence en 15 días', is_active=True,
                       membership_end=(now + timedelta(days=15)).isoformat()),
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            clients,  # clients
            [],       # payments
        ]

        client = _make_client(mock)
        response = client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})

        data = json.loads(response.data)
        # c1 (hoy), c2 (3d), c3 (7d) → 3. c4 (15d) no.
        assert data['data']['expiringThisWeek'] == 3


class TestTopPayingClients:
    """Verifica el ranking de top clientes"""

    def test_top_clients_returned_in_response(self):
        """topPayingClients está presente en la respuesta"""
        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            [],  # clients
            [],  # payments
        ]

        client = _make_client(mock)
        response = client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})

        data = json.loads(response.data)
        assert 'topPayingClients' in data['data']
        assert isinstance(data['data']['topPayingClients'], list)


class TestAccessControl:
    """Verifica control de acceso"""

    def test_unauthorized_without_token(self):
        """Sin token → 401"""
        mock = create_mock_service()

        with patch('services.firebase_service.FirebaseService', return_value=mock):
            from app import create_app
            app = create_app()
            app.config['TESTING'] = True
            client = app.test_client()

        response = client.get('/api/reports/dashboard')
        assert response.status_code == 401

    def test_cashier_can_access(self):
        """Rol cashier tiene acceso al dashboard"""
        mock = create_mock_service(role='cashier', uid='cashier-123')
        mock.query_firestore.side_effect = [
            [],  # clients
            [],  # payments
        ]

        client = _make_client(mock)
        response = client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})
        assert response.status_code == 200


class TestDeletedClientExclusion:
    """Métricas derivadas de clientes excluyen eliminados; las de pagos los mantienen"""

    def test_deleted_client_excluded_from_active_count(self):
        """5 activos de los cuales 1 está eliminado → activeClients == 4"""
        clients = [
            make_client('c1', 'Activo 1', is_active=True, membership_end=_future_days(30)),
            make_client('c2', 'Activo 2', is_active=True, membership_end=_future_days(20)),
            make_client('c3', 'Activo 3', is_active=True, membership_end=_future_days(10)),
            make_client('c4', 'Activo 4', is_active=True, membership_end=_future_days(5)),
            make_client('c5', 'Activo eliminado', is_active=True, membership_end=_future_days(30), is_deleted=True),
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            clients,  # clients
            [],       # payments
        ]

        response = _dashboard_with(mock)
        assert response.status_code == 200
        data = json.loads(response.data)
        assert data['data']['activeClients'] == 4

    def test_deleted_client_excluded_from_overdue_count(self):
        """5 vencidos de los cuales 1 está eliminado → overdueClients == 4"""
        clients = [
            make_client('c1', 'Moroso 1', is_active=True, membership_end=_past_days(10)),
            make_client('c2', 'Moroso 2', is_active=True, membership_end=_past_days(8)),
            make_client('c3', 'Moroso 3', is_active=True, membership_end=_past_days(6)),
            make_client('c4', 'Moroso 4', is_active=True, membership_end=_past_days(4)),
            make_client('c5', 'Moroso eliminado', is_active=True, membership_end=_past_days(10), is_deleted=True),
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            clients,  # clients
            [],       # payments
        ]

        response = _dashboard_with(mock)
        data = json.loads(response.data)
        assert data['data']['overdueClients'] == 4

    def test_deleted_client_excluded_from_expiring_count(self):
        """3 vencen esta semana, 1 de ellos eliminado → expiringThisWeek == 2"""
        # El dashboard compara contra datetime.utcnow() llamado en la request:
        # usar fechas UTC con margen (nunca exactamente 'ahora') para no depender
        # de la zona horaria ni de milisegundos de diferencia (gotcha del baseline).
        utc_now = datetime.utcnow()
        clients = [
            make_client('c1', 'Vence pronto 1', is_active=True, membership_end=(utc_now + timedelta(days=1)).isoformat()),
            make_client('c2', 'Vence pronto 2', is_active=True, membership_end=(utc_now + timedelta(days=3)).isoformat()),
            make_client('c3', 'Vence pronto eliminado', is_active=True, membership_end=(utc_now + timedelta(days=5)).isoformat(), is_deleted=True),
            make_client('c4', 'Vence lejos', is_active=True, membership_end=(utc_now + timedelta(days=30)).isoformat()),
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            clients,  # clients
            [],       # payments
        ]

        response = _dashboard_with(mock)
        data = json.loads(response.data)
        assert data['data']['expiringThisWeek'] == 2

    def test_legacy_client_without_field_counted(self):
        """Cliente legacy sin isDeleted cuenta como activo"""
        legacy = make_client('c1', 'Legacy', is_active=True, membership_end=_future_days(30))
        legacy.pop('isDeleted', None)  # campo ausente

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            [legacy],  # clients
            [],        # payments
        ]

        response = _dashboard_with(mock)
        data = json.loads(response.data)
        assert data['data']['activeClients'] == 1

    def test_deleted_clients_payments_included_in_top_paying_and_income(self):
        """Los pagos de un cliente eliminado SIGUEN contando en topPayingClients y todayIncome
        (el estado del cliente no altera la contabilidad; solo se excluyen pagos anulados)"""
        # createdAt en UTC para que todayIncome (que compara contra utcnow)
        # sea determinista en cualquier zona horaria (gotcha del baseline).
        utc_now = datetime.utcnow()
        clients = [
            make_client('c1', 'Eliminado', is_active=True, membership_end=_future_days(30), is_deleted=True),
            make_client('c2', 'Activo', is_active=True, membership_end=_future_days(30)),
        ]
        payments = [
            make_payment('c1', 'Eliminado', 1000, created_at=utc_now) for _ in range(5)
        ] + [
            make_payment('c2', 'Activo', 500, created_at=utc_now)
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            clients,   # clients
            payments,  # payments
        ]

        response = _dashboard_with(mock)
        assert response.status_code == 200
        data = json.loads(response.data)

        # Métricas de clientes: el eliminado no cuenta
        assert data['data']['activeClients'] == 1

        # Métricas de pagos: el cliente eliminado SÍ cuenta
        assert data['data']['topPayingClients'] == [
            {'clientId': 'c1', 'clientName': 'Eliminado', 'paymentCount': 5},
            {'clientId': 'c2', 'clientName': 'Activo', 'paymentCount': 1},
        ]
        assert data['data']['todayIncome'] == 5500

    def test_archived_client_excluded_from_client_metrics_but_payments_count(self):
        """Archivado: fuera de activeClients, pero su pago SÍ cuenta en todayIncome/top"""
        utc_now = datetime.utcnow()
        archived = make_client('c2', 'Archivado', is_active=True, membership_end=_future_days(30))
        archived['archived'] = True
        clients = [
            make_client('c1', 'Activo', is_active=True, membership_end=_future_days(30)),
            archived,
        ]
        payments = [
            make_payment('c2', 'Archivado', 1500, created_at=utc_now),
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [clients, payments]

        response = _dashboard_with(mock)
        assert response.status_code == 200
        data = json.loads(response.data)

        assert data['data']['activeClients'] == 1
        assert data['data']['todayIncome'] == 1500
        assert data['data']['topPayingClients'] == [
            {'clientId': 'c2', 'clientName': 'Archivado', 'paymentCount': 1}
        ]


class TestRecentClients:
    """recentClients: top 5 por createdAt DESC, desde la lista ya traída (0 lecturas extra)"""

    def test_recent_clients_top5_desc_order(self):
        """6 clientes → 5 más recientes, orden DESC, con los campos del contrato"""
        now = datetime.now()
        clients = [
            make_client(f'c{i}', f'Cliente {i}', created_at=now - timedelta(days=i))
            for i in range(6)
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            clients,  # clients
            [],       # payments
        ]

        response = _dashboard_with(mock)
        assert response.status_code == 200
        data = json.loads(response.data)
        recent = data['data']['recentClients']

        assert len(recent) == 5
        # DESC: c0 (más reciente) primero; c5 (más viejo) excluido
        assert [c['id'] for c in recent] == ['c0', 'c1', 'c2', 'c3', 'c4']
        assert all(c['id'] != 'c5' for c in recent)
        # Contrato: id, name, email, membershipEnd, status
        for c in recent:
            assert set(c.keys()) == {'id', 'name', 'email', 'membershipEnd', 'status'}
        assert recent[0]['name'] == 'Cliente 0'
        assert recent[0]['email'] == 'c0@test.com'

    def test_recent_clients_deleted_excluded(self):
        """Cliente soft-deleted (aunque sea el más reciente) NO aparece"""
        now = datetime.now()
        clients = [
            make_client('c-del', 'Borrado', created_at=now, is_deleted=True),
            make_client('c1', 'Reciente 1', created_at=now - timedelta(days=1)),
            make_client('c2', 'Reciente 2', created_at=now - timedelta(days=2)),
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            clients,  # clients
            [],       # payments
        ]

        response = _dashboard_with(mock)
        data = json.loads(response.data)
        recent = data['data']['recentClients']

        assert [c['id'] for c in recent] == ['c1', 'c2']

    def test_recent_clients_empty_when_no_clients(self):
        """Sin clientes → recentClients == []"""
        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            [],  # clients
            [],  # payments
        ]

        response = _dashboard_with(mock)
        data = json.loads(response.data)
        assert data['data']['recentClients'] == []

    def test_legacy_client_without_created_at_sorts_last(self):
        """Cliente legacy sin createdAt no rompe el sort y queda al final"""
        now = datetime.now()
        clients = [
            make_client('c1', 'Con fecha', created_at=now - timedelta(days=1)),
            make_client('c-legacy', 'Legacy'),  # sin createdAt
        ]

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            clients,  # clients
            [],       # payments
        ]

        response = _dashboard_with(mock)
        data = json.loads(response.data)
        recent = data['data']['recentClients']

        assert [c['id'] for c in recent] == ['c1', 'c-legacy']


class TestPaymentsQueryWindow:
    """El query de payments del dashboard acota la ventana createdAt en Firestore"""

    def test_payments_query_has_created_at_lower_bound(self):
        """El 2do call (payments) incluye createdAt >= (now - 30d) + businessId"""
        # admin (no super_admin): businessId se toma del usuario, no del query param
        mock = create_mock_service(role='admin', business_id='biz-1')
        mock.query_firestore.side_effect = [
            [],  # clients
            [],  # payments
        ]

        response = _dashboard_with(mock)
        assert response.status_code == 200

        payments_call = mock.query_firestore.call_args_list[1]
        assert payments_call.args[0] == 'payments'
        filters = payments_call.kwargs['filters']

        # businessId + ventana createdAt >=
        assert {'field': 'businessId', 'operator': '==', 'value': 'biz-1'} in filters
        window = [f for f in filters if f['field'] == 'createdAt' and f['operator'] == '>=']
        assert len(window) == 1
        assert isinstance(window[0]['value'], datetime)


class TestTodayIncomeBusinessTimezone:
    """El dia del negocio es local, no UTC.

    Regresion: a las 22:30 locales (02:30 UTC del dia siguiente) un pago de
    las 10:00 locales quedaba fuera de todayIncome.
    """

    def test_payment_earlier_today_counts_even_if_utc_is_next_day(self, monkeypatch):
        from utils.business_time import business_tz

        biz = business_tz()
        fixed_now = datetime(2026, 10, 29, 22, 30, tzinfo=biz)

        monkeypatch.setattr('routes.reports.business_now', lambda: fixed_now)
        monkeypatch.setattr('routes.reports.business_tz', lambda: biz)

        # 10:00 locales del 29 (naive) -> 14:00 UTC del 29
        morning_local = datetime(2026, 10, 29, 10, 0)

        mock = create_mock_service()
        mock.query_firestore.side_effect = [
            [],  # clients
            [make_payment('c1', 'Juan', 85000, created_at=morning_local)],
        ]

        client = _make_client(mock)
        response = client.get('/api/reports/dashboard', headers={'Authorization': 'Bearer test-token'})

        data = json.loads(response.data)
        assert data['data']['todayIncome'] == 85000
