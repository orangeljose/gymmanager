import React, { useState, useEffect, useMemo, useRef } from 'react';
import { Link } from 'react-router-dom';
import { Search, Plus, ChevronLeft, ChevronRight, X, Calendar, Trash2 } from 'lucide-react';
import toast from 'react-hot-toast';
import { useAuth } from '@/hooks/useAuth';
import { useClients } from '@/hooks/useClients';
import { usePlans } from '@/hooks/usePlans';
import type { Client, ClientFilters, ClientStatus, Branch, Payment } from '@/types';
import { apiService } from '@/services/api';
import { invalidateDashboardCache } from '@/utils/dashboardCache';
import { toLocalMidnight, formatDate as formatDateUtil } from '@/utils/dates';
import { imageUrl, initials } from '@/utils/images';
import { isRecentClient } from '@/utils/clients';

export const ClientsPage: React.FC = () => {
  const { user, selectedBusinessId } = useAuth();
  const effectiveBusinessId = selectedBusinessId || user?.businessId || "";
  const { clients, loading, error, pagination, fetchClients, searchClients } = useClients(effectiveBusinessId || '');
  const { plans } = usePlans(effectiveBusinessId);
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState<ClientStatus | 'expiring' | ''>('');
  const [branches, setBranches] = useState<Branch[]>([]);
  const [branchFilter, setBranchFilter] = useState<string>('');
  const [deleteTarget, setDeleteTarget] = useState<Client | null>(null);
  const [deleteClientPayments, setDeleteClientPayments] = useState<Payment[] | null>(null);
  const [loadingDeletePayments, setLoadingDeletePayments] = useState(false);
  const [alsoDeletePayment, setAlsoDeletePayment] = useState(false);
  const [deleting, setDeleting] = useState(false);

  const canDeleteClient = user?.role === 'super_admin' || user?.role === 'admin' || user?.role === 'branch_admin';

  // Build plan name lookup map
  const planNameMap = useMemo(() => {
    const map: Record<string, string> = {};
    plans.forEach(plan => { map[plan.id] = plan.name; });
    return map;
  }, [plans]);

  useEffect(() => {
    if (effectiveBusinessId) {
      apiService.getBranches(effectiveBusinessId).then(res => {
        if (res.success && res.data) setBranches(res.data);
      });
    }
  }, [effectiveBusinessId]);

  // Page owns the initial + businessId-change fetch (single fetch owner)
  useEffect(() => {
    if (effectiveBusinessId) {
      fetchClients();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [effectiveBusinessId]);

  // Debounced fetch for search/status/branch — skips first render (initial fetch already ran)
  const isFirstRender = useRef(true);
  useEffect(() => {
    if (isFirstRender.current) {
      isFirstRender.current = false;
      return;
    }
    const delayDebounce = setTimeout(() => {
      if (searchTerm.trim()) {
        searchClients(searchTerm.trim(), buildClientFilters(1));
      } else {
        fetchClients(buildClientFilters(1));
      }
    }, 300);
    return () => clearTimeout(delayDebounce);
  }, [searchTerm, statusFilter, branchFilter]);

  const handleStatusFilter = (status: ClientStatus | 'expiring' | '') => {
    setStatusFilter(status);
  };

  // Mapea la selección del dropdown a filtros de la API: 'expiring' → expiringSoon,
  // cualquier otro status → {status}. Nunca envía ambos.
  const buildClientFilters = (page?: number): ClientFilters => ({
    status: statusFilter === 'expiring' ? undefined : (statusFilter || undefined),
    expiringSoon: statusFilter === 'expiring' ? true : undefined,
    branchId: branchFilter || undefined,
    page,
  });

  const handlePageChange = (newPage: number) => {
    if (searchTerm.trim()) {
      searchClients(searchTerm.trim(), buildClientFilters(newPage));
    } else {
      fetchClients(buildClientFilters(newPage));
    }
  };

  const getStatusBadge = (status: string) => {
    switch (status) {
      case 'active':
        return 'bg-green-100 text-green-800';
      case 'expired':
        return 'bg-red-100 text-red-800';
      case 'suspended':
        return 'bg-yellow-100 text-yellow-800';
    }
  };

  const getMissingFields = (client: any): string[] => {
    const missing: string[] = [];
    if (!client.email) missing.push('email');
    if (!client.phone) missing.push('teléfono');
    if (!client.documentId) missing.push('cédula');
    return missing;
  };

  const formatDate = (dateString: string) => {
    return formatDateUtil(dateString);
  };

  const formatCurrency = (cents: number) =>
    new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(cents / 100);

  // Al abrir la modal de eliminar, consultar los pagos vigentes del cliente:
  // solo se ofrece eliminarlos cuando tiene exactamente uno y es un cliente reciente.
  useEffect(() => {
    if (!deleteTarget) {
      setDeleteClientPayments(null);
      setLoadingDeletePayments(false);
      setAlsoDeletePayment(false);
      return;
    }
    let cancelled = false;
    setLoadingDeletePayments(true);
    apiService.getClientPayments(deleteTarget.id)
      .then((res) => {
        if (cancelled) return;
        const active = res.success && res.data ? res.data.filter((p) => !p.isDeleted) : [];
        setDeleteClientPayments(active);
        setAlsoDeletePayment(active.length === 1 && isRecentClient(deleteTarget.createdAt));
      })
      .catch(() => {
        if (!cancelled) {
          setDeleteClientPayments(null);
          setAlsoDeletePayment(false);
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingDeletePayments(false);
      });
    return () => {
      cancelled = true;
    };
  }, [deleteTarget]);

  const getDaysRemaining = (membershipEnd: string) => {
    if (!membershipEnd) return null;
    const today = toLocalMidnight(new Date());
    const end = toLocalMidnight(membershipEnd);
    return Math.round((end.getTime() - today.getTime()) / (1000 * 60 * 60 * 24));
  };

  const handleDeleteClient = async () => {
    if (!deleteTarget) return;
    const deletePayment = alsoDeletePayment && deleteClientPayments?.length === 1;
    try {
      setDeleting(true);
      const response = await apiService.deleteClient(deleteTarget.id, deletePayment);
      if (response.success) {
        invalidateDashboardCache();
        toast.success(deletePayment ? 'Cliente y pago eliminados correctamente' : 'Cliente eliminado correctamente');
        setDeleteTarget(null);
        fetchClients(buildClientFilters());
      } else {
        toast.error(response.error?.message || 'Error al eliminar el cliente');
      }
    } catch (err: any) {
      toast.error(err.message || 'Error al eliminar el cliente');
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="p-6">
      <div className="flex justify-between items-center mb-6">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">Clientes</h1>
          <p className="text-gray-600 mt-1">{pagination.total} clientes registrados</p>
        </div>
        {(user?.role === 'super_admin' || user?.role === 'admin') && (
          <Link to="/clients/new" className="btn btn-primary">
            <Plus className="h-4 w-4 mr-2" />
            Nuevo Cliente
          </Link>
        )}
      </div>

      <div className="card">
        <div className="p-4 border-b flex flex-col md:flex-row md:items-end gap-4">
          <div className="relative flex-1 w-full md:w-auto">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-gray-400" />
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="Buscar por nombre, cédula, email o teléfono..."
              className="input pl-10 w-full"
            />
            {searchTerm && (
              <button
                onClick={() => setSearchTerm('')}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <div>
              <label className="block text-sm font-medium text-gray-700 mb-1">Estado</label>
              <select
                value={statusFilter}
                onChange={(e) => handleStatusFilter(e.target.value as ClientStatus | 'expiring' | '')}
                className="input w-36"
              >
                <option value="">Todos</option>
                <option value="active">Activos</option>
                <option value="expired">Vencidos</option>
                <option value="expiring">Próximos 7 días</option>
              </select>
            </div>
            {user?.role === 'super_admin' && (
              <div>
                <label className="block text-sm font-medium text-gray-700 mb-1">Sucursal</label>
                <select
                  value={branchFilter}
                  onChange={(e) => {
                    setBranchFilter(e.target.value);
                  }}
                  className="input w-44"
                >
                  <option value="">Todas</option>
                  {branches.map(b => (
                    <option key={b.id} value={b.id}>{b.name}</option>
                  ))}
                </select>
              </div>
            )}
            {(statusFilter || branchFilter) && (
              <button
                onClick={() => {
                  setStatusFilter('');
                  setBranchFilter('');
                }}
                className="btn btn-ghost text-sm"
              >
                Limpiar
              </button>
            )}
          </div>
        </div>

        {loading ? (
          <div className="flex items-center justify-center h-64">
            <div className="loading-spinner h-10 w-10" />
          </div>
        ) : error ? (
          <div className="p-8 text-center text-red-600">{error}</div>
        ) : clients.length === 0 ? (
          <div className="p-12 text-center">
            <p className="text-gray-500">No se encontraron clientes</p>
            {(user?.role === 'super_admin' || user?.role === 'admin') && (
              <Link to="/clients/new" className="btn btn-primary mt-4">
                <Plus className="h-4 w-4 mr-2" />
                Registrar primer cliente
              </Link>
            )}
          </div>
        ) : (
          <>
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead className="bg-gray-50 border-b">
                  <tr>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Cliente</th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Cédula</th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Teléfono</th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Plan</th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Vencimiento</th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Estado</th>
                    <th className="px-4 py-3 text-right text-xs font-medium text-gray-500 uppercase tracking-wider">Acciones</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-200">
                  {clients.map((client) => {
                    const daysRemaining = getDaysRemaining(client.membershipEnd);
                    const isExpiringSoon = daysRemaining !== null && daysRemaining >= 0 && daysRemaining <= 7;
                    const isExpired = daysRemaining !== null && daysRemaining < 0;
                    const hasNoMembership = daysRemaining === null;
                    return (
                      <tr 
                        key={client.id} 
                        className={`hover:bg-gray-50 ${isExpiringSoon ? 'bg-yellow-50' : isExpired ? 'bg-red-50' : ''}`}
                      >
                        <td className="px-4 py-3">
                          <Link to={`/clients/${client.id}`} className="block">
                            <div className="flex items-center gap-3">
                              {client.photoUrl ? (
                                <img
                                  src={imageUrl(client.photoUrl, 'avatar')}
                                  alt={client.name}
                                  loading="lazy"
                                  className="h-9 w-9 rounded-full object-cover ring-2 ring-gray-100"
                                />
                              ) : (
                                <span className="flex h-9 w-9 items-center justify-center rounded-full bg-primary-100 text-xs font-semibold text-primary-700">
                                  {initials(client.name)}
                                </span>
                              )}
                              <div className="min-w-0">
                                <div className="flex items-center gap-2">
                                  <span className="font-medium text-gray-900 hover:text-primary-600">{client.name}</span>
                                  {getMissingFields(client).length > 0 && (
                                    <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-semibold bg-gray-200 text-gray-700">
                                      ⚠ Datos incompletos
                                    </span>
                                  )}
                                </div>
                                <div className="text-sm text-gray-500">{client.email || 'Sin email'}</div>
                              </div>
                            </div>
                          </Link>
                        </td>
                        <td className="px-4 py-3 text-sm text-gray-700">{client.documentId || '-'}</td>
                        <td className="px-4 py-3 text-sm text-gray-700">{client.phone || '-'}</td>
                        <td className="px-4 py-3 text-sm text-gray-700">
                          {planNameMap[client.membershipPlanId] || client.membershipPlanId}
                        </td>
                        <td className="px-4 py-3 text-sm">
                          <div className="flex items-center gap-2">
                            <span className="text-gray-900">{formatDate(client.membershipEnd)}</span>
                            {isExpiringSoon && (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-orange-100 text-orange-700">
                                <Calendar className="h-3 w-3" />
                                {daysRemaining === 0 ? 'Hoy' : `${daysRemaining}d`}
                              </span>
                            )}
                            {isExpired && (
                              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-semibold bg-red-100 text-red-700">
                                Vencido
                              </span>
                            )}
                          </div>
                          <div className={`text-xs mt-1 ${isExpired ? 'text-red-600' : hasNoMembership ? 'text-gray-400' : isExpiringSoon ? 'text-yellow-600' : 'text-gray-500'}`}>
                            {hasNoMembership ? 'Sin membresía' :
                              isExpired ? `Vencido hace ${Math.abs(daysRemaining)} días` :
                                daysRemaining === 0 ? 'Vence hoy' :
                                  `${daysRemaining} días restantes`}
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <span className={`px-2 py-1 rounded-full text-xs font-medium ${getStatusBadge(client.status)}`}>
                            {client.status === 'active' ? 'Activo' :
                              client.status === 'expired' ? 'Vencido' : 'Suspendido'}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right">
                          <div className="flex justify-end gap-1">
                            <Link to={`/clients/${client.id}`} className="btn btn-ghost btn-sm">
                              Ver
                            </Link>
                            {canDeleteClient && (
                              <button
                                onClick={() => setDeleteTarget(client)}
                                className="btn btn-ghost btn-sm text-red-600 hover:text-red-800"
                                title="Eliminar cliente"
                              >
                                <Trash2 className="h-4 w-4" />
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {pagination.pages > 1 && (
              <div className="p-4 border-t flex items-center justify-between">
                <div className="text-sm text-gray-600">
                  Página {pagination.page} de {pagination.pages}
                </div>
                <div className="flex gap-2">
                  <button
                    onClick={() => handlePageChange(pagination.page - 1)}
                    disabled={pagination.page <= 1}
                    className="btn btn-outline btn-sm"
                  >
                    <ChevronLeft className="h-4 w-4" />
                  </button>
                  <button
                    onClick={() => handlePageChange(pagination.page + 1)}
                    disabled={pagination.page >= pagination.pages}
                    className="btn btn-outline btn-sm"
                  >
                    <ChevronRight className="h-4 w-4" />
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {deleteTarget && (
        <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-lg shadow-xl w-full max-w-md">
            <div className="flex justify-between items-center p-4 border-b">
              <h3 className="text-lg font-semibold">Eliminar Cliente</h3>
              <button onClick={() => setDeleteTarget(null)} className="btn btn-ghost btn-sm">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="p-4">
              <p className="text-sm text-gray-700 mb-2">
                ¿Estás seguro de eliminar al cliente <strong>{deleteTarget.name}</strong>?
              </p>
              {loadingDeletePayments ? (
                <p className="text-sm text-gray-500 mb-4">Revisando pagos del cliente...</p>
              ) : deleteClientPayments && deleteClientPayments.length === 1 ? (
                <div className="mb-4">
                  <p className="text-sm text-gray-600 mb-2">
                    Este cliente tiene un único pago registrado:
                  </p>
                  <label className="flex items-start gap-2 text-sm text-gray-700 bg-gray-50 border border-gray-200 rounded-md p-3 cursor-pointer">
                    <input
                      type="checkbox"
                      className="mt-0.5"
                      checked={alsoDeletePayment}
                      onChange={(e) => setAlsoDeletePayment(e.target.checked)}
                      disabled={deleting}
                    />
                    <span>
                      Eliminar también el pago de{' '}
                      <strong>{formatCurrency(deleteClientPayments[0].amount)}</strong> del{' '}
                      {formatDate(deleteClientPayments[0].paymentDate || deleteClientPayments[0].createdAt)} (recibo{' '}
                      {deleteClientPayments[0].receiptNumber}).
                    </span>
                  </label>
                  <p className="text-xs text-gray-500 mt-2">
                    {alsoDeletePayment
                      ? 'El pago se eliminará y dejará de contar en los reportes de ingresos.'
                      : 'Si no lo marcás, el pago seguirá contando en los reportes de ingresos.'}
                  </p>
                </div>
              ) : (
                <p className="text-sm text-gray-500 mb-4">
                  Los pagos del cliente se conservarán y seguirán contando en los reportes de ingresos.
                </p>
              )}
              <div className="flex justify-end gap-2">
                <button
                  onClick={() => setDeleteTarget(null)}
                  className="btn btn-outline"
                  disabled={deleting}
                >
                  Cancelar
                </button>
                <button
                  onClick={handleDeleteClient}
                  disabled={deleting || loadingDeletePayments}
                  className="btn btn-danger"
                >
                  {deleting ? 'Eliminando...' : 'Eliminar Cliente'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};