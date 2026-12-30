"""
Rutas de gestión de clientes para GymManager
"""
import logging
from datetime import datetime, timezone, timedelta
from flask import Blueprint, request, jsonify, g
from google.api_core.exceptions import FailedPrecondition
from middleware.auth_middleware import require_auth, require_role, validate_branch_access
from services.firebase_service import FirebaseService
from services import storage_service
from services.membership_service import MembershipService
from models.client import ClientCreateSchema, ClientUpdateSchema, ClientModel
from utils.validators import validate_pagination, validate_choice, clean_image_url
from utils.business_time import business_now

logger = logging.getLogger(__name__)

clients_bp = Blueprint('clients', __name__, url_prefix='/api/clients')


def _as_utc(value):
    """Normaliza un valor de fecha (datetime, DatetimeWithNanoseconds o ISO) a UTC."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _within_window(value, start, end):
    """True si value cae dentro de [start, end]."""
    parsed = _as_utc(value)
    return parsed is not None and start <= parsed <= end


def _effective_status(membership_end, now):
    """
    Estado real del cliente derivado de membershipEnd (fuente de verdad).

    El campo `status` almacenado puede quedar desactualizado: nada lo escribe
    a 'expired' cuando la membresía vence. Sin membresía (None) ⇒ 'expired'.
    """
    end = _as_utc(membership_end)
    return 'active' if end is not None and end >= now else 'expired'

@clients_bp.route('', methods=['GET', 'OPTIONS'])
@require_auth
def get_clients():
    """
    Lista clientes con filtros y paginación
    
    Query Parameters:
        branchId: string (optional) - Filtrar por sede
        status: string (optional) - active, expired
        expiringSoon: boolean (optional) - true para clientes con membresía
            venciendo en los próximos 7 días (tiene precedencia sobre status)
        search: string (optional) - Buscar por nombre, cédula, email o teléfono
        page: integer (optional) - Número de página (default: 1)
        limit: integer (optional) - Items por página (default: 20, max: 100)
    
    Response (200):
    {
        "success": true,
        "data": [...],
        "meta": {
            "total": 45,
            "page": 1,
            "limit": 20,
            "pages": 3
        }
    }
    """
    try:
        # Obtener parámetros de query
        branch_id = request.args.get('branchId')
        status = request.args.get('status')
        search = request.args.get('search', '').strip()

        # archived: vista separada. Por defecto se excluyen los archivados.
        archived_raw = request.args.get('archived', '').strip().lower()
        only_archived = False
        if archived_raw:
            if archived_raw in ('true', '1'):
                only_archived = True
            elif archived_raw in ('false', '0'):
                only_archived = False
            else:
                return jsonify({
                    'success': False,
                    'error': {
                        'code': 400,
                        'message': 'archived debe ser true o false'
                    }
                }), 400

        # expiringSoon: solo acepta true/false (o 1/0). Cualquier otro valor → 400.
        expiring_soon_raw = request.args.get('expiringSoon', '').strip().lower()
        expiring_soon = None
        if expiring_soon_raw:
            if expiring_soon_raw in ('true', '1'):
                expiring_soon = True
            elif expiring_soon_raw in ('false', '0'):
                expiring_soon = False
            else:
                return jsonify({
                    'success': False,
                    'error': {
                        'code': 400,
                        'message': 'expiringSoon debe ser true o false'
                    }
                }), 400
        
        # Validar paginación
        page = int(request.args.get('page', 1))
        limit = int(request.args.get('limit', 20))
        pagination = validate_pagination(page, limit)
        
        # Construir filtros
        filters = []
        
        # Filtro por negocio del usuario
        user_business_id = g.current_user.get('businessId')
        user_role = g.current_user.get('role')

        # super_admin ve todo o puede filtrar por query param
        if user_role == 'super_admin':
            filter_business_id = request.args.get('businessId')
            if filter_business_id:
                filters.append({'field': 'businessId', 'operator': '==', 'value': filter_business_id})
        elif user_business_id:
            filters.append({'field': 'businessId', 'operator': '==', 'value': user_business_id})
        
        # Filtro por sede (si el usuario no es super admin y tiene sede asignada)
        if g.current_user.get('role') != 'super_admin':
            user_branch_id = g.current_user.get('branchId')
            if user_branch_id:
                filters.append({'field': 'branchId', 'operator': '==', 'value': user_branch_id})
        elif branch_id:
            # Validar acceso a la sede
            if not validate_branch_access(branch_id):
                return jsonify({
                    'success': False,
                    'error': {
                        'code': 403,
                        'message': 'No tienes acceso a esta sede'
                    }
                }), 403
            filters.append({'field': 'branchId', 'operator': '==', 'value': branch_id})
        
        # Filtro por status: se valida aquí pero se aplica en Python más abajo.
        # El campo `status` guardado puede estar desactualizado; la fuente de
        # verdad es membershipEnd (ver _effective_status).
        if expiring_soon is not True and status:
            valid_statuses = ['active', 'expired']
            if status not in valid_statuses:
                return jsonify({
                    'success': False,
                    'error': {
                        'code': 400,
                        'message': f'Status debe ser uno de: {", ".join(valid_statuses)}'
                    }
                }), 400

        # Filtro expiringSoon: membershipEnd dentro de [now, now + 7 días] en Firestore.
        # Requiere los índices compuestos (businessId, membershipEnd) y
        # (businessId, branchId, membershipEnd) — ver design D2.
        if expiring_soon is True:
            now = datetime.now(timezone.utc)
            filters.append({'field': 'membershipEnd', 'operator': '>=', 'value': now})
            filters.append({'field': 'membershipEnd', 'operator': '<=', 'value': now + timedelta(days=7)})
        
        # Búsqueda por nombre, cédula, email o teléfono
        if search:
            # Se hace en Python después de obtener los clientes base
            pass
        
        # Ejecutar query (sin búsqueda por texto para evitar índices)
        firebase_service = FirebaseService()
        try:
            all_clients = firebase_service.query_firestore(
                'clients',
                filters=filters
            )
        except FailedPrecondition:
            # Falta el índice compuesto (businessId, membershipEnd) para
            # expiringSoon. Fallback: consultar sin el rango y filtrar la
            # ventana en memoria, para no devolver una lista vacía engañosa.
            logger.warning(
                "Falta el índice compuesto para expiringSoon en clients; "
                "filtrando la ventana en memoria (consulta más costosa)."
            )
            base_filters = [f for f in filters if f.get('field') != 'membershipEnd']
            all_clients = firebase_service.query_firestore('clients', filters=base_filters)
            window_start = datetime.now(timezone.utc)
            window_end = window_start + timedelta(days=7)
            all_clients = [
                c for c in all_clients
                if _within_window(c.get('membershipEnd'), window_start, window_end)
            ]
        
        # Excluir clientes eliminados (soft delete) ANTES de búsqueda/orden/paginación
        # para mantener meta.total correcto. Un cliente legacy sin el campo isDeleted
        # se trata como no eliminado (cubre también la búsqueda de quick-pay).
        all_clients = [c for c in all_clients if not c.get('isDeleted', False)]

        # Archivados y operativos son vistas separadas: por defecto se excluyen
        # los archivados; con archived=true se listan SOLO los archivados.
        if only_archived:
            all_clients = [c for c in all_clients if c.get('archived', False)]
        else:
            all_clients = [c for c in all_clients if not c.get('archived', False)]

        # Estado efectivo (membershipEnd) — se normaliza y se usa para filtrar.
        status_now = datetime.now(timezone.utc)
        for c in all_clients:
            c['status'] = _effective_status(c.get('membershipEnd'), status_now)

        if expiring_soon is not True and status:
            all_clients = [c for c in all_clients if c['status'] == status]
        
        # Filtrar por búsqueda en Python (nombre, cédula, email o teléfono)
        if search:
            search_lower = search.lower()
            all_clients = [
                c for c in all_clients
                if search_lower in (c.get('name') or '').lower()
                or search_lower in (c.get('documentId') or '').lower()
                or search_lower in (c.get('email') or '').lower()
                or search_lower in (c.get('phone') or '').lower()
            ]
        
        # Ordenar por nombre
        all_clients.sort(key=lambda c: (c.get('name') or '').lower())
        
        # Paginar en Python
        total = len(all_clients)
        start_idx = (page - 1) * limit
        clients = all_clients[start_idx:start_idx + limit]
        pages = (total + limit - 1) // limit if limit > 0 else 0
        
        logger.info(f"Listados {len(clients)} clientes (página {pagination['page']})")
        
        return jsonify({
            'success': True,
            'data': clients,
            'meta': {
                'total': total,
                'page': pagination['page'],
                'limit': pagination['limit'],
                'pages': pages
            }
        }), 200
        
    except Exception as e:
        logger.error(f"Error listando clientes: {str(e)}")
        return jsonify({
            'success': False,
            'error': {
                'code': 500,
                'message': 'Error interno del servidor'
            }
        }), 500

# Días de membresía vencida a partir de los cuales un cliente puede archivarse.
ARCHIVE_EXPIRED_DEFAULT_DAYS = 60


@clients_bp.route('/archive-expired', methods=['POST', 'OPTIONS'])
@require_auth
@require_role(['super_admin', 'admin'])
def archive_expired_clients():
    """
    Archiva (o previsualiza con dryRun) los clientes con membresía vencida
    hace más de `days` días (default 60).

    Request Body:
    {
        "businessId": "biz-1",   // requerido para super_admin
        "days": 60,              // opcional, default 60
        "dryRun": true           // default true: solo devuelve la lista
    }

    Regla:
    - Excluye clientes eliminados (isDeleted) y ya archivados.
    - Excluye clientes sin membershipEnd (no se puede determinar el vencimiento).
    - Excluye clientes con pagos vigentes creados después del corte, como
      salvaguarda ante una membresía sin actualizar.
    - Archivar es independiente de isDeleted: el cliente desaparece de la
      operación pero sus pagos siguen contando en los reportes.
    """
    try:
        firebase_service = FirebaseService()
        payload = request.get_json(silent=True) or {}

        user_role = g.current_user.get('role')
        business_id = payload.get('businessId') or request.args.get('businessId')
        if user_role == 'super_admin':
            if not business_id:
                return jsonify({
                    'success': False,
                    'error': {
                        'code': 400,
                        'message': 'businessId es requerido para super_admin'
                    }
                }), 400
        else:
            business_id = g.current_user.get('businessId')

        if not business_id:
            return jsonify({
                'success': False,
                'error': {
                    'code': 400,
                    'message': 'No se pudo determinar el negocio'
                }
            }), 400

        days_raw = payload.get('days', ARCHIVE_EXPIRED_DEFAULT_DAYS)
        try:
            days = int(days_raw)
        except (TypeError, ValueError):
            return jsonify({
                'success': False,
                'error': {
                    'code': 400,
                    'message': 'days debe ser un número entero'
                }
            }), 400
        if days < 1:
            return jsonify({
                'success': False,
                'error': {
                    'code': 400,
                    'message': 'days debe ser mayor que 0'
                }
            }), 400

        dry_run = payload.get('dryRun', True)
        if not isinstance(dry_run, bool):
            return jsonify({
                'success': False,
                'error': {
                    'code': 400,
                    'message': 'dryRun debe ser true o false'
                }
            }), 400

        cutoff = business_now() - timedelta(days=days)

        clients = firebase_service.query_firestore(
            'clients',
            filters=[{'field': 'businessId', 'operator': '==', 'value': business_id}]
        )

        # Salvaguarda: clientes con pagos vigentes recientes no se archivan.
        try:
            recent_payments = firebase_service.query_firestore(
                'payments',
                filters=[
                    {'field': 'businessId', 'operator': '==', 'value': business_id},
                    {'field': 'createdAt', 'operator': '>=', 'value': cutoff}
                ]
            )
            recent_client_ids = {
                p.get('clientId')
                for p in recent_payments
                if not p.get('isDeleted', False) and p.get('clientId')
            }
        except Exception as exc:
            logger.warning(f"No se pudieron consultar pagos recientes para archivar: {exc}")
            return jsonify({
                'success': False,
                'error': {
                    'code': 500,
                    'message': 'No se pudo validar pagos recientes; no se archivó ningún cliente'
                }
            }), 500

        candidates = []
        for c in clients:
            if c.get('isDeleted', False) or c.get('archived', False):
                continue
            membership_end = _as_utc(c.get('membershipEnd'))
            if membership_end is None or membership_end >= cutoff:
                continue
            if c.get('id') in recent_client_ids:
                continue
            candidates.append(c)

        candidates.sort(key=lambda c: (c.get('name') or '').lower())

        if dry_run:
            return jsonify({
                'success': True,
                'data': {
                    'dryRun': True,
                    'days': days,
                    'cutoff': cutoff.isoformat(),
                    'count': len(candidates),
                    'clients': [
                        {
                            'id': c.get('id'),
                            'name': c.get('name'),
                            'documentId': c.get('documentId'),
                            'membershipEnd': c.get('membershipEnd').isoformat()
                            if hasattr(c.get('membershipEnd'), 'isoformat')
                            else c.get('membershipEnd'),
                        }
                        for c in candidates
                    ]
                }
            }), 200

        uid = g.current_user.get('uid')
        now_iso = datetime.now(timezone.utc).isoformat()
        reason = (
            'expired_over_60_days'
            if days == ARCHIVE_EXPIRED_DEFAULT_DAYS
            else f'expired_over_{days}_days'
        )
        updates = [
            ('clients', c.get('id'), {
                'archived': True,
                'archivedAt': now_iso,
                'archivedBy': uid,
                'archiveReason': reason,
            })
            for c in candidates
        ]
        for i in range(0, len(updates), 450):
            if not firebase_service.batch_update(updates[i:i + 450]):
                return jsonify({
                    'success': False,
                    'error': {
                        'code': 500,
                        'message': 'Error al archivar clientes'
                    }
                }), 500

        logger.info(
            f"Clientes archivados en negocio {business_id}: {len(candidates)} "
            f"(vencidos hace más de {days} días)"
        )
        return jsonify({
            'success': True,
            'data': {
                'dryRun': False,
                'days': days,
                'cutoff': cutoff.isoformat(),
                'count': len(candidates),
                'archivedIds': [c.get('id') for c in candidates],
            }
        }), 200

    except Exception as e:
        logger.error(f"Error archivando clientes vencidos: {str(e)}")
        return jsonify({
            'success': False,
            'error': {
                'code': 500,
                'message': 'Error interno del servidor'
            }
        }), 500


@clients_bp.route('/<client_id>/restore', methods=['POST', 'OPTIONS'])
@require_auth
@require_role(['super_admin', 'admin', 'branch_admin'])
def restore_client(client_id):
    """
    Restaura un cliente archivado (archived=false). No revive clientes eliminados.

    Response (200): { "success": true, "data": { "id": "...", "archived": false } }
    Response (400): El cliente no está archivado
    Response (404): Cliente no encontrado o eliminado
    Response (403): Sin acceso al negocio/sede del cliente
    """
    try:
        firebase_service = FirebaseService()
        client = firebase_service.get_document('clients', client_id)
        if not client or client.get('isDeleted', False):
            return jsonify({
                'success': False,
                'error': {
                    'code': 404,
                    'message': 'Cliente no encontrado'
                }
            }), 404

        client_business_id = client.get('businessId')
        client_branch_id = client.get('branchId')
        user_business_id = g.current_user.get('businessId')
        user_branch_id = g.current_user.get('branchId')

        if client_business_id != user_business_id and g.current_user.get('role') != 'super_admin':
            return jsonify({
                'success': False,
                'error': {
                    'code': 403,
                    'message': 'No tienes acceso a este cliente'
                }
            }), 403

        if g.current_user.get('role') != 'super_admin' and user_branch_id and client_branch_id != user_branch_id:
            return jsonify({
                'success': False,
                'error': {
                    'code': 403,
                    'message': 'No tienes acceso a este cliente'
                }
            }), 403

        if not client.get('archived', False):
            return jsonify({
                'success': False,
                'error': {
                    'code': 400,
                    'message': 'El cliente no está archivado'
                }
            }), 400

        now_iso = datetime.now(timezone.utc).isoformat()
        success = firebase_service.update_document('clients', client_id, {
            'archived': False,
            'archivedAt': None,
            'archivedBy': None,
            'restoredAt': now_iso,
            'restoredBy': g.current_user.get('uid'),
        })

        if success:
            logger.info(f"Cliente restaurado: {client_id}")
            return jsonify({
                'success': True,
                'data': {
                    'id': client_id,
                    'archived': False
                }
            }), 200

        return jsonify({
            'success': False,
            'error': {
                'code': 500,
                'message': 'Error al restaurar cliente'
            }
        }), 500

    except Exception as e:
        logger.error(f"Error restaurando cliente {client_id}: {str(e)}")
        return jsonify({
            'success': False,
            'error': {
                'code': 500,
                'message': 'Error interno del servidor'
            }
        }), 500


@clients_bp.route('/<client_id>', methods=['GET', 'OPTIONS'])
@require_auth
def get_client(client_id):
    """
    Obtiene un cliente por su ID
    
    Response (200):
    {
        "success": true,
        "data": {
            "id": "client-001",
            "name": "Juan Pérez",
            "email": "juan@example.com",
            ...
        }
    }
    """
    try:
        firebase_service = FirebaseService()
        
        # Obtener cliente
        client = firebase_service.get_document('clients', client_id)
        if not client:
            return jsonify({
                'success': False,
                'error': {
                    'code': 404,
                    'message': 'Cliente no encontrado'
                }
            }), 404
        
        # Cliente eliminado (soft delete) se trata como no encontrado
        if client.get('isDeleted', False):
            return jsonify({
                'success': False,
                'error': {
                    'code': 404,
                    'message': 'Cliente no encontrado'
                }
            }), 404
        
        # Convertir timestamps a strings
        client = ClientModel.from_firestore(client, client_id)
        
        # Validar acceso al negocio del cliente
        client_business_id = client.get('businessId')
        user_business_id = g.current_user.get('businessId')
        
        if client_business_id != user_business_id and g.current_user.get('role') != 'super_admin':
            return jsonify({
                'success': False,
                'error': {
                    'code': 403,
                    'message': 'No tienes acceso a este cliente'
                }
            }), 403
        
        # Validar acceso a la sede del cliente (si no es super admin)
        client_branch_id = client.get('branchId')
        if g.current_user.get('role') != 'super_admin':
            user_branch_id = g.current_user.get('branchId')
            # Admin sin sucursal asignada puede acceder a clientes de su negocio
            if user_branch_id and client_branch_id != user_branch_id:
                return jsonify({
                    'success': False,
                    'error': {
                        'code': 403,
                        'message': 'No tienes acceso a este cliente'
                    }
                }), 403
        
        logger.info(f"Cliente obtenido: {client_id}")

        # Estado efectivo derivado de membershipEnd (el campo guardado se
        # desactualiza cuando la membresía vence).
        client['status'] = _effective_status(
            client.get('membershipEnd'), datetime.now(timezone.utc)
        )

        return jsonify({
            'success': True,
            'data': client
        }), 200
        
    except Exception as e:
        logger.error(f"Error obteniendo cliente {client_id}: {str(e)}")
        return jsonify({
            'success': False,
            'error': {
                'code': 500,
                'message': 'Error interno del servidor'
            }
        }), 500

@clients_bp.route('', methods=['POST', 'OPTIONS'])
@require_auth
@require_role(['super_admin', 'admin', 'branch_admin'])
def create_client():
    """
    Crea un nuevo cliente
    
    Request Body:
    {
        "name": "María García",
        "email": "maria@example.com",
        "phone": "+1234567892",
        "documentId": "87654321",
        "branchId": "sede-norte",
        "businessId": "gimnasio-central",
        "membershipPlanId": "plan-mensual",
        "notes": "Viene por referencia"
    }
    """
    try:
        # Obtener y validar datos
        data = request.get_json()
        if not data:
            return jsonify({
                'success': False,
                'error': {
                    'code': 400,
                    'message': 'Se requieren datos en el cuerpo del request'
                }
            }), 400
        
        # Validar datos con el schema
        schema = ClientCreateSchema(data)
        client_data = schema.to_dict()

        try:
            client_data['photoUrl'] = clean_image_url(client_data.get('photoUrl'))
        except ValueError as exc:
            return jsonify({
                'success': False,
                'error': {'code': 400, 'message': str(exc)}
            }), 400
        
        # Validar acceso a la sede
        branch_id = client_data.get('branchId')
        if g.current_user.get('role') != 'super_admin':
            user_branch_id = g.current_user.get('branchId')
            # Admin sin sucursal asignada puede crear en cualquier sede de su negocio
            if user_branch_id and branch_id != user_branch_id:
                return jsonify({
                    'success': False,
                    'error': {
                        'code': 403,
                        'message': 'No puedes crear clientes en esta sede'
                    }
                }), 403
        
        # Validar que no exista un cliente con la misma cédula
        document_id = client_data.get('documentId', '').strip()
        if document_id:
            firebase_service = FirebaseService()
            existing = firebase_service.query_firestore(
                'clients',
                filters=[{'field': 'documentId', 'operator': '==', 'value': document_id}]
            )
            if existing:
                return jsonify({
                    'success': False,
                    'error': {
                        'code': 409,
                        'message': f'Ya existe un cliente con la cédula {document_id}'
                    }
                }), 409
        
        # Validar que el plan de membresía exista (si se proporciona)
        membership_service = MembershipService()
        plan_id = client_data.get('membershipPlanId')
        if plan_id:
            plan = membership_service.get_plan_by_id(plan_id)
            if not plan:
                return jsonify({
                    'success': False,
                    'error': {
                        'code': 404,
                        'message': 'Plan de membresía no encontrado'
                    }
                }), 404
        
        # Agregar información adicional
        user_role = g.current_user.get('role')
        if user_role == 'super_admin':
            # Super_admin usa el businessId del request (selector de negocio)
            client_data['businessId'] = client_data.get('businessId') or request.args.get('businessId')
        else:
            client_data['businessId'] = g.current_user.get('businessId')
        if not client_data['businessId']:
            return jsonify({
                'success': False,
                'error': {
                    'code': 400,
                    'message': ('Selecciona un negocio antes de continuar'
                                if user_role == 'super_admin'
                                else 'Tu usuario no tiene un negocio asignado')
                }
            }), 400
        client_data['registeredBy'] = g.current_user.get('uid')
        
        # Calcular fechas de membresía
        now_utc = datetime.now(timezone.utc)
        
        # Sin pago: sin membresía (null). NO usar un placeholder "now - 1 día"
        # porque contamina el cálculo de extend_membership cuando luego se
        # registra un pago retroactivo (max(placeholder, fecha_pago) = placeholder).
        client_data['membershipStart'] = None
        client_data['membershipEnd'] = None
        client_data['status'] = 'expired'
        
        # Crear cliente
        firebase_service = FirebaseService()
        created_client = firebase_service.create_document('clients', client_data)
        
        if created_client:
            logger.info(f"Cliente creado exitosamente: {created_client.get('id')}")
            return jsonify({
                'success': True,
                'data': created_client
            }), 201
        else:
            return jsonify({
                'success': False,
                'error': {
                    'code': 500,
                    'message': 'Error al crear cliente'
                }
            }), 500
        
    except ValueError as e:
        logger.warning(f"Error de validación creando cliente: {str(e)}")
        errors = e.args[0].get('errors', ['Error de validación'])
        return jsonify({
            'success': False,
            'error': {
                'code': 400,
                'message': '; '.join(errors)
            }
        }), 400
    except Exception as e:
        logger.error(f"Error creando cliente: {str(e)}")
        return jsonify({
            'success': False,
            'error': {
                'code': 500,
                'message': 'Error interno del servidor'
            }
        }), 500

@clients_bp.route('/<client_id>', methods=['PUT', 'OPTIONS'])
@require_auth
@require_role(['super_admin', 'admin', 'branch_admin'])
def update_client(client_id):
    """
    Actualiza un cliente existente
    
    Request Body:
    {
        "name": "María García López",
        "phone": "+1234567893",
        "notes": "Cambió de horario",
        "status": "expired"
    }
    """
    try:
        # Verificar que el cliente exista
        firebase_service = FirebaseService()
        client = firebase_service.get_document('clients', client_id)
        if not client:
            return jsonify({
                'success': False,
                'error': {
                    'code': 404,
                    'message': 'Cliente no encontrado'
                }
            }), 404
        
        # Cliente eliminado (soft delete) no se puede actualizar
        if client.get('isDeleted', False):
            return jsonify({
                'success': False,
                'error': {
                    'code': 404,
                    'message': 'Cliente no encontrado'
                }
            }), 404

        # Cliente archivado: debe restaurarse antes de editarse
        if client.get('archived', False):
            return jsonify({
                'success': False,
                'error': {
                    'code': 400,
                    'message': 'El cliente está archivado. Restáuralo antes de editarlo.'
                }
            }), 400
        
        # Validar acceso al negocio y sede
        client_business_id = client.get('businessId')
        client_branch_id = client.get('branchId')
        user_business_id = g.current_user.get('businessId')
        user_branch_id = g.current_user.get('branchId')
        
        if client_business_id != user_business_id and g.current_user.get('role') != 'super_admin':
            return jsonify({
                'success': False,
                'error': {
                    'code': 403,
                    'message': 'No tienes acceso a este cliente'
                }
            }), 403
        
        if g.current_user.get('role') != 'super_admin' and user_branch_id and client_branch_id != user_branch_id:
            return jsonify({
                'success': False,
                'error': {
                    'code': 403,
                    'message': 'No tienes acceso a este cliente'
                }
            }), 403
        
        # Obtener y validar datos de actualización
        data = request.get_json()
        if not data:
            return jsonify({
                'success': False,
                'error': {
                    'code': 400,
                    'message': 'Se requieren datos en el cuerpo del request'
                }
            }), 400
        
        # Validar con el schema
        schema = ClientUpdateSchema(data)
        update_data = schema.to_dict()

        if 'photoUrl' in update_data:
            try:
                update_data['photoUrl'] = clean_image_url(update_data.get('photoUrl'))
            except ValueError as exc:
                return jsonify({
                    'success': False,
                    'error': {'code': 400, 'message': str(exc)}
                }), 400

        # Cambio de sede: validar alcance del usuario.
        if 'branchId' in update_data:
            role = g.current_user.get('role')
            user_branch_id = g.current_user.get('branchId')
            user_business_id = g.current_user.get('businessId')

            if role != 'super_admin' and user_branch_id:
                # Usuario acotado a sede no puede mover el cliente a otra.
                update_data['branchId'] = user_branch_id
            else:
                branch = firebase_service.get_document('branches', update_data['branchId'])
                if not branch:
                    return jsonify({
                        'success': False,
                        'error': {'code': 400, 'message': 'La sede indicada no existe'}
                    }), 400
                if role != 'super_admin' and branch.get('businessId') != user_business_id:
                    return jsonify({
                        'success': False,
                        'error': {'code': 403, 'message': 'No tienes acceso a esa sede'}
                    }), 403

        # Actualizar cliente
        success = firebase_service.update_document('clients', client_id, update_data)
        
        if success:
            # Si cambió (o se quitó) la foto, borrar el asset anterior.
            if 'photoUrl' in update_data:
                previous_photo = client.get('photoUrl')
                if previous_photo and previous_photo != update_data.get('photoUrl'):
                    storage_service.delete_image_for_url(previous_photo)
            logger.info(f"Cliente actualizado: {client_id}")
            return jsonify({
                'success': True,
                'data': {
                    'id': client_id,
                    **update_data
                }
            }), 200
        else:
            return jsonify({
                'success': False,
                'error': {
                    'code': 500,
                    'message': 'Error al actualizar cliente'
                }
            }), 500
        
    except ValueError as e:
        logger.warning(f"Error de validación actualizando cliente {client_id}: {str(e)}")
        errors = e.args[0].get('errors', ['Error de validación'])
        return jsonify({
            'success': False,
            'error': {
                'code': 400,
                'message': '; '.join(errors)
            }
        }), 400
    except Exception as e:
        logger.error(f"Error actualizando cliente {client_id}: {str(e)}")
        return jsonify({
            'success': False,
            'error': {
                'code': 500,
                'message': 'Error interno del servidor'
            }
        }), 500

@clients_bp.route('/<client_id>', methods=['DELETE', 'OPTIONS'])
@require_auth
@require_role(['super_admin', 'admin', 'branch_admin'])
def delete_client(client_id):
    """
    Elimina (soft delete) un cliente. Por defecto conserva sus pagos.

    Query Parameters:
        deletePayments: boolean (optional) - Si es true y el cliente tiene
            exactamente un pago vigente, lo elimina también (soft delete) en
            el mismo batch atómico. Con 2 o más pagos vigentes responde 400.

    Path Parameters:
        clientId: string - ID del cliente a eliminar

    Response (200):
    {
        "success": true,
        "data": {
            "id": "client-001",
            "deletedPayments": 0
        }
    }

    Response (400): deletePayments inválido o cliente con más de un pago vigente
    Response (404): Cliente no encontrado o ya eliminado
    Response (403): Sin acceso al negocio/sede del cliente
    """
    try:
        firebase_service = FirebaseService()
        
        # Verificar que el cliente exista y no esté ya eliminado
        client = firebase_service.get_document('clients', client_id)
        if not client or client.get('isDeleted', False):
            return jsonify({
                'success': False,
                'error': {
                    'code': 404,
                    'message': 'Cliente no encontrado'
                }
            }), 404
        
        # Validar acceso al negocio y sede (inline: branchId se conoce tras el fetch,
        # por lo que validate_branch_access como decorador no aplica aquí)
        client_business_id = client.get('businessId')
        client_branch_id = client.get('branchId')
        user_business_id = g.current_user.get('businessId')
        user_branch_id = g.current_user.get('branchId')
        
        if client_business_id != user_business_id and g.current_user.get('role') != 'super_admin':
            return jsonify({
                'success': False,
                'error': {
                    'code': 403,
                    'message': 'No tienes acceso a este cliente'
                }
            }), 403
        
        if g.current_user.get('role') != 'super_admin' and user_branch_id and client_branch_id != user_branch_id:
            return jsonify({
                'success': False,
                'error': {
                    'code': 403,
                    'message': 'No tienes acceso a este cliente'
                }
            }), 403
        
        # Flag opcional: eliminar también el pago cuando el cliente tiene
        # exactamente un pago vigente.
        delete_payments_raw = request.args.get('deletePayments', '').strip().lower()
        if delete_payments_raw and delete_payments_raw not in ('true', '1', 'false', '0'):
            return jsonify({
                'success': False,
                'error': {
                    'code': 400,
                    'message': 'deletePayments debe ser true o false'
                }
            }), 400
        delete_payments = delete_payments_raw in ('true', '1')

        uid = g.current_user.get('uid')
        now_iso = datetime.now(timezone.utc).isoformat()
        client_update = {
            'isDeleted': True,
            'deletedBy': uid,
            'deletedAt': now_iso
        }
        deleted_payments = 0

        if delete_payments:
            client_payments = firebase_service.query_firestore(
                'payments',
                filters=[{'field': 'clientId', 'operator': '==', 'value': client_id}]
            )
            active_payments = [p for p in client_payments if not p.get('isDeleted', False)]

            if len(active_payments) > 1:
                return jsonify({
                    'success': False,
                    'error': {
                        'code': 400,
                        'message': 'Solo se puede eliminar el pago si el cliente tiene exactamente un pago vigente'
                    }
                }), 400

            if len(active_payments) == 1:
                payment_id = active_payments[0].get('id')
                payment_update = {
                    'isDeleted': True,
                    'deletedBy': uid,
                    'deletedAt': now_iso,
                    'deletedReason': 'client_deleted_single_payment'
                }
                # Cliente y pago se actualizan en un único batch atómico.
                success = firebase_service.batch_update([
                    ('clients', client_id, client_update),
                    ('payments', payment_id, payment_update)
                ])
                deleted_payments = 1
            else:
                success = firebase_service.update_document('clients', client_id, client_update)
        else:
            # Por defecto los pagos se conservan y siguen contando en reportes.
            success = firebase_service.update_document('clients', client_id, client_update)
        
        if success:
            logger.info(f"Cliente eliminado (soft delete): {client_id} (pagos eliminados: {deleted_payments})")
            return jsonify({
                'success': True,
                'data': {
                    'id': client_id,
                    'deletedPayments': deleted_payments
                }
            }), 200
        else:
            return jsonify({
                'success': False,
                'error': {
                    'code': 500,
                    'message': 'Error al eliminar cliente'
                }
            }), 500
        
    except Exception as e:
        logger.error(f"Error eliminando cliente {client_id}: {str(e)}")
        return jsonify({
            'success': False,
            'error': {
                'code': 500,
                'message': 'Error interno del servidor'
            }
        }), 500

@clients_bp.route('/<client_id>/payments', methods=['GET', 'OPTIONS'])
@require_auth
def get_client_payments(client_id):
    """
    Obtiene el historial de pagos de un cliente
    
    Response (200):
    {
        "success": true,
        "data": [
            {
                "id": "payment-001",
                "amount": 35000,
                "method": "cash",
                "receiptNumber": "P-20260414-001",
                ...
            }
        ]
    }
    """
    try:
        # Verificar que el cliente exista
        firebase_service = FirebaseService()
        client = firebase_service.get_document('clients', client_id)
        if not client:
            return jsonify({
                'success': False,
                'error': {
                    'code': 404,
                    'message': 'Cliente no encontrado'
                }
            }), 404
        
        # Cliente eliminado (soft delete) se trata como no encontrado
        if client.get('isDeleted', False):
            return jsonify({
                'success': False,
                'error': {
                    'code': 404,
                    'message': 'Cliente no encontrado'
                }
            }), 404
        
        # Validar acceso al negocio y sede
        client_business_id = client.get('businessId')
        client_branch_id = client.get('branchId')
        user_business_id = g.current_user.get('businessId')
        user_branch_id = g.current_user.get('branchId')
        
        if client_business_id != user_business_id and g.current_user.get('role') != 'super_admin':
            return jsonify({
                'success': False,
                'error': {
                    'code': 403,
                    'message': 'No tienes acceso a este cliente'
                }
            }), 403
        
        if g.current_user.get('role') != 'super_admin' and user_branch_id and client_branch_id != user_branch_id:
            return jsonify({
                'success': False,
                'error': {
                    'code': 403,
                    'message': 'No tienes acceso a este cliente'
                }
            }), 403
        
        # Obtener pagos del cliente
        from services.payment_service import PaymentService
        payment_service = PaymentService()
        payments = payment_service.get_client_payments(client_id, client_business_id)
        
        logger.info(f"Obtenidos {len(payments)} pagos para cliente {client_id}")
        
        return jsonify({
            'success': True,
            'data': payments
        }), 200
        
    except Exception as e:
        logger.error(f"Error obteniendo pagos del cliente {client_id}: {str(e)}")
        return jsonify({
            'success': False,
            'error': {
                'code': 500,
                'message': 'Error interno del servidor'
            }
        }), 500
