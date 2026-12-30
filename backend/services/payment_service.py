"""
Servicio para gestión de pagos y sincronización
"""
import logging
import os
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone, timedelta
from .firebase_service import FirebaseService
from .membership_service import MembershipService

logger = logging.getLogger(__name__)

class PaymentService:
    """Servicio para lógica de pagos"""
    
    def __init__(self):
        self.firebase_service = FirebaseService()
        self.membership_service = MembershipService()
    
    def generate_receipt_number(self, business_id: str) -> str:
        """Genera numero de recibo unico P-YYYYMMDD-XXX"""
        try:
            today = datetime.now()
            date_str = today.strftime('%Y%m%d')

            # Secuencia vía count() de Firestore: costo constante (1 lectura por
            # cada 1000 entradas de índice), NO enumera el historial de pagos.
            # Sin filtro isDeleted: los soft-deleted cuentan (preserva len+1).
            count = self.firebase_service.count_firestore(
                'payments',
                filters=[{'field': 'businessId', 'operator': '==', 'value': business_id}]
            )
            seq = count + 1
            receipt_number = f'P-{date_str}-{seq:03d}'

            logger.info(f"Receipt number generado: {receipt_number} para negocio {business_id}")
            return receipt_number

        except Exception as e:
            # Fallback con timestamp (único hasta milisegundos): se usa si count()
            # falla o llega al techo. NUNCA fabricar -001 (riesgo de duplicados).
            logger.error(f"Error generando receipt number, usando fallback timestamp: {str(e)}")
            return f'P-{datetime.now().strftime("%Y%m%d-%H%M%S%f")}'
    
    def register_payment(self, data: Dict[str, Any], current_user: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Registra un nuevo pago con toda la lógica de negocio
        
        Args:
            data: Datos del pago
            current_user: Información del usuario autenticado
            
        Returns:
            Dict con datos del pago creado o None si hay error
        """
        try:
            # Validaciones previas
            client_id = data.get('clientId')
            amount = data.get('amount')
            plan_id = data.get('membershipPlanId')
            branch_id = data.get('branchId')
            logger.info(f"[DEBUG register_payment] client={client_id}, amount={amount}, plan={plan_id}, branch={branch_id}")
            
            # Validar cliente existente y activo
            client = self.firebase_service.get_document('clients', client_id)
            if not client:
                logger.error(f"[DEBUG] Cliente no encontrado: {client_id}")
                return None
            
            if not client.get('isActive', False):
                logger.error(f"[DEBUG] Cliente inactivo: {client_id}")
                return None

            if client.get('archived', False):
                raise ValueError({"errors": ["El cliente está archivado. Restáuralo antes de registrar un pago."]})
            
            # Validar monto contra plan
            if not self.membership_service.validate_payment_amount(client_id, amount, plan_id):
                logger.error(f"[DEBUG] Amount validation failed for {client_id}")
                raise ValueError({"errors": ["El monto no coincide con el precio del plan seleccionado"]})
            
            # Validar que la sede pertenezca al negocio del usuario
            user_business_id = current_user.get('businessId')
            user_branch_id = current_user.get('branchId')
            
            # Validar acceso a la sede
            if current_user.get('role') != 'super_admin':
                # Admin sin sucursal asignada puede operar en cualquier sede de su negocio
                if user_branch_id and branch_id != user_branch_id:
                    logger.error(f"Usuario no tiene acceso a la sede: {branch_id}")
                    return None
            
            # Determinar businessId: super_admin usa el del cliente
            payment_business_id = user_business_id
            if current_user.get('role') == 'super_admin' and not payment_business_id:
                # Tomar businessId del cliente
                payment_business_id = client.get('businessId')
            
            # Obtener información del cliente para denormalización
            client_name = client.get('name', 'Cliente Desconocido')
            
            # Extender membresía del cliente (solo si el pago no es muy antiguo)
            months_paid = data.get('monthsPaid', 1)
            payment_date_str = data.get('paymentDate')
            skip_extension = False
            logger.info(f"[DEBUG] paymentDate from request: {payment_date_str}")
            
            if payment_date_str:
                plan = self.membership_service.get_plan_by_id(plan_id)
                if plan:
                    duration_days = plan.get('durationDays', 30) * months_paid
                    payment_date = datetime.fromisoformat(payment_date_str) if isinstance(payment_date_str, str) else payment_date_str
                    if payment_date.tzinfo is None:
                        payment_date = payment_date.replace(tzinfo=timezone.utc)
                    # Si payment_date + duration < today, saltar extensión
                    if payment_date + timedelta(days=duration_days) < datetime.now(timezone.utc):
                        skip_extension = True
                        logger.info(f"[DEBUG] Pago antiguo detectado ({payment_date_str}), no se extiende membresía")
                        # Usar fechas del plan desde la fecha de pago
                        membership_update = {
                            'membershipStart': payment_date.isoformat(),
                            'membershipEnd': (payment_date + timedelta(days=duration_days)).isoformat(),
                            'status': 'expired',
                            'planName': plan.get('name', 'Plan'),
                            'planPrice': plan.get('price', amount)
                        }
                        # Escribir las fechas reales en el documento del cliente
                        # (el pago ya venció, pero el cliente debe reflejar su vencimiento
                        # real y no el valor por defecto de create_client "now - 1 día").
                        # NO tocar isActive: un cliente con membresía vencida debe poder
                        # renovar (registrar un nuevo pago).
                        self.firebase_service.update_document('clients', client_id, {
                            'membershipStart': membership_update['membershipStart'],
                            'membershipEnd': membership_update['membershipEnd'],
                            'membershipPlanId': plan_id,
                            'status': 'expired'
                        })
            
            if not skip_extension:
                logger.info(f"[DEBUG] No skip - calling extend_membership")
                membership_update = self.membership_service.extend_membership(
                    client_id, plan_id, months_paid,
                    anchor_date=payment_date if 'payment_date' in locals() else None
                )
                
                if not membership_update:
                    logger.error(f"[DEBUG] Membership extension failed for {client_id}")
                    return None
            
            # Generar número de recibo
            receipt_number = self.generate_receipt_number(payment_business_id)
            
            # Preparar datos del pago
            payment_data = {
                'clientId': client_id,
                'clientName': client_name,
                'amount': amount,
                'method': data.get('method'),
                'reference': data.get('reference'),
                'paymentAccountId': data.get('paymentAccountId'),
                'membershipPlanId': plan_id,
                'planName': membership_update.get('planName', 'Plan'),
                'planPrice': membership_update.get('planPrice', amount),
                'startDate': membership_update.get('membershipStart'),
                'endDate': membership_update.get('membershipEnd'),
                'branchId': branch_id,
                'businessId': payment_business_id,
                'registeredBy': current_user.get('uid'),
                'registeredByName': current_user.get('name', 'Usuario'),
                'receiptNumber': receipt_number,
                'syncedAt': datetime.now(),  # Online = synced immediately
                'paymentDate': data.get('paymentDate'),  # Fecha real del pago (si se especifica)
                'monthsPaid': months_paid,
                'isDeleted': False
            }
            
            # Crear pago en Firestore
            created_payment = self.firebase_service.create_document('payments', payment_data)
            
            if created_payment:
                logger.info(f"Pago registrado exitosamente: {receipt_number}")
                return created_payment
            else:
                logger.error("No se pudo registrar el pago")
                return None
                
        except ValueError:
            raise
        except Exception as e:
            logger.error(f"Error registrando pago: {str(e)}")
            return None
    
    def delete_payment(self, payment_id: str, current_user: Dict[str, Any]) -> Dict[str, Any]:
        """
        Elimina (soft delete) un pago y recalcula la membresía del cliente.

        Args:
            payment_id: ID del pago a eliminar
            current_user: Información del usuario autenticado

        Returns:
            Dict con status ('not_found' | 'forbidden' | 'success') y data
        """
        try:
            payment = self.firebase_service.get_document('payments', payment_id)
            if not payment or payment.get('isDeleted', False):
                logger.warning(f"Pago no encontrado o ya eliminado: {payment_id}")
                return {'status': 'not_found', 'data': None}

            # Verificación de sede en línea (mismo patrón que register_payment)
            role = current_user.get('role')
            if role != 'super_admin':
                user_branch_id = current_user.get('branchId')
                # Admin sin sucursal asignada puede eliminar pagos de cualquier sede
                if user_branch_id and user_branch_id != payment.get('branchId'):
                    logger.warning(
                        f"Usuario sin acceso a la sede del pago {payment_id}: "
                        f"branch {user_branch_id} != {payment.get('branchId')}"
                    )
                    return {'status': 'forbidden', 'data': None}

            # Soft delete: marcar isDeleted y preservar el resto (audit trail)
            success = self.firebase_service.update_document(
                'payments', payment_id, {'isDeleted': True}
            )
            if not success:
                logger.error(f"No se pudo marcar como eliminado el pago: {payment_id}")
                return {'status': 'not_found', 'data': None}

            client_id = payment.get('clientId')
            membership = None
            if client_id:
                membership = self.membership_service.recalculate_membership(client_id)

            logger.info(f"Pago eliminado (soft delete): {payment_id}")
            return {'status': 'success', 'data': membership}

        except Exception as e:
            logger.error(f"Error eliminando pago {payment_id}: {str(e)}")
            return {'status': 'not_found', 'data': None}
    
    def sync_offline_payments(
        self, 
        payments_list: List[Dict[str, Any]], 
        current_user: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Sincroniza múltiples pagos registrados offline
        
        Args:
            payments_list: Lista de pagos offline
            current_user: Información del usuario autenticado
            
        Returns:
            Dict con resultados de sincronización
        """
        try:
            results = {
                'synced': 0,
                'failed': 0,
                'results': []
            }
            
            for payment_data in payments_list:
                local_id = payment_data.get('localId')
                registered_at = payment_data.get('registeredAt')
                
                try:
                    # Preparar datos para registro normal
                    sync_data = payment_data.copy()
                    
                    # Agregar información del usuario actual
                    sync_data['registeredBy'] = current_user.get('uid')
                    sync_data['registeredByName'] = current_user.get('name', 'Usuario')
                    
                    # Validar que el pago no exista ya
                    client_id = sync_data.get('clientId')
                    existing_payments = self.firebase_service.query_firestore(
                        'payments',
                        filters=[
                            {'field': 'clientId', 'operator': '==', 'value': client_id},
                            {'field': 'registeredAt', 'operator': '>=', 'value': registered_at}
                        ]
                    )
                    
                    # Si ya existe un pago para este cliente después de esta fecha, es conflicto
                    conflict = False
                    for existing in existing_payments:
                        if (existing.get('clientId') == client_id and 
                            existing.get('createdAt') > registered_at):
                            conflict = True
                            break
                    
                    if conflict:
                        results['results'].append({
                            'localId': local_id,
                            'status': 'conflict',
                            'message': 'El cliente ya tiene un pago registrado después de esta fecha'
                        })
                        results['failed'] += 1
                        continue
                    
                    # Registrar pago
                    created_payment = self.register_payment(sync_data, current_user)
                    
                    if created_payment:
                        # Marcar como sincronizado
                        payment_id = created_payment.get('id')
                        self.firebase_service.update_document(
                            'payments', 
                            payment_id, 
                            {'syncedAt': datetime.now()}
                        )
                        
                        results['results'].append({
                            'localId': local_id,
                            'serverId': payment_id,
                            'status': 'success'
                        })
                        results['synced'] += 1
                    else:
                        results['results'].append({
                            'localId': local_id,
                            'status': 'error',
                            'message': 'Error al registrar pago'
                        })
                        results['failed'] += 1
                        
                except Exception as e:
                    logger.error(f"Error sincronizando pago {local_id}: {str(e)}")
                    results['results'].append({
                        'localId': local_id,
                        'status': 'error',
                        'message': str(e)
                    })
                    results['failed'] += 1
            
            logger.info(f"Sincronización completada: {results['synced']} exitosos, {results['failed']} fallidos")
            return results
            
        except Exception as e:
            logger.error(f"Error en sincronización de pagos: {str(e)}")
            return {
                'synced': 0,
                'failed': len(payments_list),
                'results': []
            }
    
    def get_client_payments(self, client_id: str, business_id: str = None, limit: int = 50) -> List[Dict[str, Any]]:
        """
        Obtiene el historial de pagos de un cliente
        
        Args:
            client_id: ID del cliente
            business_id: ID del negocio (opcional, para filtrar)
            limit: Límite de resultados
            
        Returns:
            Lista de pagos del cliente
        """
        try:
            filters = [{'field': 'clientId', 'operator': '==', 'value': client_id}]
            if business_id:
                filters.append({'field': 'businessId', 'operator': '==', 'value': business_id})
            
            payments = self.firebase_service.query_firestore(
                'payments',
                filters=filters,
                order_by='createdAt',
                direction='DESC',
                limit=limit
            )
            
            # Filtrar eliminados en Python (Firestore where excluye docs sin el campo)
            payments = [p for p in payments if not p.get('isDeleted', False)]
            
            logger.info(f"Obtenidos {len(payments)} pagos para cliente {client_id}")
            return payments
            
        except Exception as e:
            logger.error(f"Error obteniendo pagos del cliente {client_id}: {str(e)}")
            return []
    
    def get_payment_report(
        self, 
        start_date: str, 
        end_date: str, 
        business_id: str = None,
        branch_id: str = None,
        method: str = None
    ) -> Optional[Dict[str, Any]]:
        """
        Genera reporte de pagos con filtros
        
        Args:
            start_date: Fecha inicio (YYYY-MM-DD)
            end_date: Fecha fin (YYYY-MM-DD)
            business_id: ID de negocio (opcional)
            branch_id: ID de sede (opcional)
            method: Método de pago (opcional)
            
        Returns:
            Dict con resumen del reporte
        """
        try:
            # Construir filtros
            filters = [
                {'field': 'createdAt', 'operator': '>=', 'value': start_date},
                {'field': 'createdAt', 'operator': '<=', 'value': end_date + 'T23:59:59'}
            ]
            
            if business_id:
                filters.append({'field': 'businessId', 'operator': '==', 'value': business_id})
            
            if branch_id:
                filters.append({'field': 'branchId', 'operator': '==', 'value': branch_id})
            
            if method:
                filters.append({'field': 'method', 'operator': '==', 'value': method})
            
            # Obtener pagos
            payments = self.firebase_service.query_firestore(
                'payments',
                filters=filters,
                order_by='createdAt',
                direction='ASC'
            )
            
            # Filtrar eliminados en Python (Firestore where excluye docs sin el campo)
            payments = [p for p in payments if not p.get('isDeleted', False)]

            # Excluir pagos de clientes borrados (soft delete) del reporte
            if business_id:
                deleted_client_ids = {
                    c['id'] for c in self.firebase_service.query_firestore(
                        'clients',
                        filters=[{'field': 'businessId', 'operator': '==', 'value': business_id}]
                    )
                    if c.get('isDeleted', False)
                }
                payments = [p for p in payments if p.get('clientId') not in deleted_client_ids]

            # Calcular resumen
            total_amount = sum(p.get('amount', 0) for p in payments)
            total_payments = len(payments)
            average_amount = total_amount // total_payments if total_payments > 0 else 0
            
            # Agrupar por método
            by_method = {}
            for payment in payments:
                method = payment.get('method', 'other')
                by_method[method] = by_method.get(method, 0) + payment.get('amount', 0)
            
            result = {
                'summary': {
                    'totalAmount': total_amount,
                    'totalPayments': total_payments,
                    'averageAmount': average_amount
                },
                'byMethod': by_method,
                'payments': payments
            }
            
            logger.info(f"Reporte generado: {total_payments} pagos, total ${total_amount/100:.2f}")
            return result
            
        except Exception as e:
            logger.error(f"Error generando reporte de pagos: {str(e)}")
            return None
