import * as Sentry from '@sentry/react';
import { envConfig } from './firebase';
import type {
  ApiResponse,
  User,
  Client,
  ClientFilters,
  ClientFormData,
  Payment,
  PaymentFormData,
  PaymentFilters,
  Branch,
  BranchFormData,
  Business,
  MembershipPlan,
  IncomeDailyReport,
  IncomeByMethodReport,
  PaymentAccount,
  PaymentAccountFormData,
  PlanFormData,
  UserRole,
  Receipt,
  UserFormData,
  DashboardData,
  ReceiptFilters,
  AttendanceRecord,
  AttendanceStats,
  AttendanceReport,
  AttendanceFilters,
  AttendanceMethod,
  AttendanceSummary,
  ClientAttendanceStats,
  Machine,
  MachineFilters,
  MachineFormData,
  MachineMaintenance,
  MachineMaintenanceFormData,
  MachinesSummary,
  Expense,
  ExpenseFilters,
  ExpenseFormData,
  ExpenseSummary,
  ServiceReport,
  Product,
  ProductFilters,
  ProductFormData,
  ProductMovement,
  ProductMovementFormData,
  ProductReport,
  ProductSummary,
  Sale,
  SaleCreateData,
  SaleFilters
} from '@/types';

class ApiService {
  private baseURL: string;
  private defaultHeaders: Record<string, string>;

  constructor() {
    this.baseURL = envConfig.apiUrl;
    this.defaultHeaders = {
      'Content-Type': 'application/json',
    };
  }

  private async request<T>(
    endpoint: string,
    options: RequestInit = {}
  ): Promise<ApiResponse<T>> {
    const url = `${this.baseURL}${endpoint}`;
    
    // Debug logging
    console.log('🚀 API Request:', {
      url,
      method: options.method || 'GET',
      headers: {
        ...this.defaultHeaders,
        ...options.headers,
      }
    });
    
    try {
      const response = await fetch(url, {
        ...options,
        credentials: 'include', // Importante para CORS con credenciales
        headers: {
          ...this.defaultHeaders,
          ...options.headers,
        },
      });
      
      // Debug response
      console.log('📥 API Response:', {
        status: response.status,
        statusText: response.statusText,
        headers: Object.fromEntries(response.headers.entries())
      });

      const data = await response.json();

      if (!response.ok) {
        const apiError = new Error(
          data.error?.message || `HTTP error! status: ${response.status}`
        );
        // Solo los 5xx son fallas del servidor; 401/404 son parte normal del flujo.
        if (response.status >= 500) {
          Sentry.captureException(apiError, {
            tags: {
              api_status: response.status,
              api_endpoint: endpoint.split('?')[0],
            },
          });
        }
        throw apiError;
      }

      return data;
    } catch (error) {
      console.error('API request error:', error);
      throw error;
    }
  }

  private async requestWithAuth<T>(
    endpoint: string,
    options: RequestInit = {}
  ): Promise<ApiResponse<T>> {
    const token = await this.getAuthToken();
    
    if (!token) {
      throw new Error('No authentication token available');
    }

    return this.request<T>(endpoint, {
      ...options,
      headers: {
        ...options.headers,
        Authorization: `Bearer ${token}`,
      },
    });
  }

  private async getAuthToken(): Promise<string | null> {
    try {
      const { firebaseAuth } = await import('./firebase');
      return await firebaseAuth.getIdToken();
    } catch (error) {
      console.error('Error getting auth token:', error);
      return null;
    }
  }

  // Authentication
  async verifyToken(token: string): Promise<ApiResponse<User>> {
    try {
      const response = await this.request<User>('/auth/verify', {
        method: 'POST',
        body: JSON.stringify({ token }),
        credentials: 'include', // Importante para CORS
      });
      return response;
    } catch (error) {
      console.error('apiService.verifyToken error:', error);
      throw error;
    }
  }

  // Clients
  async getClients(filters: ClientFilters = {}): Promise<ApiResponse<Client[]>> {
    const params = new URLSearchParams();
    
    if (filters.businessId) params.append('businessId', filters.businessId);
    if (filters.branchId) params.append('branchId', filters.branchId);
    if (filters.status) params.append('status', filters.status);
    if (filters.expiringSoon) params.append('expiringSoon', 'true');
    if (filters.search) params.append('search', filters.search);
    if (filters.archived) params.append('archived', 'true');
    if (filters.page) params.append('page', filters.page.toString());
    if (filters.limit) params.append('limit', filters.limit.toString());

    const endpoint = `/clients${params.toString() ? `?${params.toString()}` : ''}`;
    return this.requestWithAuth<Client[]>(endpoint);
  }

  async getClient(id: string): Promise<ApiResponse<Client>> {
    return this.requestWithAuth<Client>(`/clients/${id}`);
  }

  async createClient(data: ClientFormData): Promise<ApiResponse<Client>> {
    try {
      return await this.requestWithAuth<Client>('/clients', {
        method: 'POST',
        body: JSON.stringify(data),
      });
    } catch (err: any) {
      // Extraer mensaje del backend para errores de duplicado
      throw new Error(err.message || 'Error al crear cliente');
    }
  }

  async updateClient(id: string, data: Partial<ClientFormData>): Promise<ApiResponse<Client>> {
    return this.requestWithAuth<Client>(`/clients/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async getClientPayments(id: string): Promise<ApiResponse<Payment[]>> {
    return this.requestWithAuth<Payment[]>(`/clients/${id}/payments`);
  }

  async deleteClient(id: string, deletePayments = false): Promise<ApiResponse<{ id: string }>> {
    const query = deletePayments ? '?deletePayments=true' : '';
    return this.requestWithAuth<{ id: string }>(`/clients/${id}${query}`, {
      method: 'DELETE',
    });
  }

  async archiveExpiredClients(
    days = 60,
    dryRun = true,
    businessId?: string,
  ): Promise<ApiResponse<{
    dryRun: boolean;
    days: number;
    cutoff: string;
    count: number;
    clients?: { id: string; name: string; documentId?: string | null; membershipEnd?: string | null }[];
    archivedIds?: string[];
  }>> {
    const body: Record<string, unknown> = { days, dryRun };
    if (businessId) body.businessId = businessId;
    return this.requestWithAuth('/clients/archive-expired', {
      method: 'POST',
      body: JSON.stringify(body),
    });
  }

  async restoreClient(id: string): Promise<ApiResponse<{ id: string; archived: boolean }>> {
    return this.requestWithAuth<{ id: string; archived: boolean }>(`/clients/${id}/restore`, {
      method: 'POST',
    });
  }

  // Payments
  async createPayment(data: PaymentFormData): Promise<ApiResponse<Payment>> {
    return this.requestWithAuth<Payment>('/payments', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async deletePayment(id: string): Promise<ApiResponse<{
    clientId: string;
    membershipStart: string | null;
    membershipEnd: string | null;
    membershipPlanId: string | null;
    isActive: boolean;
    status: string;
  }>> {
    return this.requestWithAuth<{
      clientId: string;
      membershipStart: string | null;
      membershipEnd: string | null;
      membershipPlanId: string | null;
      isActive: boolean;
      status: string;
    }>(`/payments/${id}`, {
      method: 'DELETE',
    });
  }

  async getReceipts(params: ReceiptFilters = {}): Promise<ApiResponse<{ receipts: Receipt[]; total: number }>> {
    const searchParams = new URLSearchParams();
    if (params.limit) searchParams.append('limit', params.limit.toString());
    if (params.offset) searchParams.append('offset', params.offset.toString());
    if (params.branchId) searchParams.append('branchId', params.branchId);
    if (params.method) searchParams.append('method', params.method);
    if (params.startDate) searchParams.append('startDate', params.startDate);
    if (params.endDate) searchParams.append('endDate', params.endDate);
    const endpoint = `/payments/receipts${searchParams.toString() ? `?${searchParams.toString()}` : ''}`;
    return this.requestWithAuth<{ receipts: Receipt[]; total: number }>(endpoint);
  }

  // Attendance
  async registerAttendance(data: {
    clientId: string;
    method?: AttendanceMethod;
    branchId?: string;
  }): Promise<ApiResponse<AttendanceRecord>> {
    return this.requestWithAuth<AttendanceRecord>('/attendance', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async getAttendance(
    filters: AttendanceFilters = {}
  ): Promise<ApiResponse<AttendanceRecord[]> & { summary?: AttendanceSummary }> {
    const params = new URLSearchParams();
    if (filters.date) params.append('date', filters.date);
    if (filters.businessId) params.append('businessId', filters.businessId);
    if (filters.branchId) params.append('branchId', filters.branchId);
    if (filters.clientId) params.append('clientId', filters.clientId);
    if (filters.page) params.append('page', filters.page.toString());
    if (filters.limit) params.append('limit', filters.limit.toString());

    const endpoint = `/attendance${params.toString() ? `?${params.toString()}` : ''}`;
    return this.requestWithAuth<AttendanceRecord[]>(endpoint);
  }

  async getClientAttendance(
    clientId: string
  ): Promise<ApiResponse<AttendanceRecord[]> & { stats?: ClientAttendanceStats }> {
    return this.requestWithAuth<AttendanceRecord[]>(`/attendance/client/${clientId}`);
  }

  async getAttendanceStats(
    params: { date?: string; branchId?: string; businessId?: string } = {}
  ): Promise<ApiResponse<AttendanceStats>> {
    const searchParams = new URLSearchParams();
    if (params.date) searchParams.append('date', params.date);
    if (params.branchId) searchParams.append('branchId', params.branchId);
    if (params.businessId) searchParams.append('businessId', params.businessId);

    const endpoint = `/attendance/stats${searchParams.toString() ? `?${searchParams.toString()}` : ''}`;
    return this.requestWithAuth<AttendanceStats>(endpoint);
  }

  async getAttendanceReport(
    startDate?: string,
    endDate?: string,
    branchId?: string,
    businessId?: string
  ): Promise<ApiResponse<AttendanceReport>> {
    const searchParams = new URLSearchParams();
    if (startDate) searchParams.append('startDate', startDate);
    if (endDate) searchParams.append('endDate', endDate);
    if (branchId) searchParams.append('branchId', branchId);
    if (businessId) searchParams.append('businessId', businessId);

    const endpoint = `/attendance/report${searchParams.toString() ? `?${searchParams.toString()}` : ''}`;
    return this.requestWithAuth<AttendanceReport>(endpoint);
  }

  // Dashboard
  async getDashboard(params: { branchId?: string; businessId?: string } = {}): Promise<ApiResponse<DashboardData>> {
    const searchParams = new URLSearchParams();
    if (params.branchId) searchParams.append('branchId', params.branchId);
    if (params.businessId) searchParams.append('businessId', params.businessId);
    const endpoint = `/reports/dashboard${searchParams.toString() ? `?${searchParams.toString()}` : ''}`;
    return this.requestWithAuth<DashboardData>(endpoint);
  }

  async syncOfflinePayments(payments: any[]): Promise<ApiResponse<any>> {
    return this.requestWithAuth<any>('/payments/sync', {
      method: 'POST',
      body: JSON.stringify({ payments }),
    });
  }

  async getPaymentReport(filters: PaymentFilters): Promise<ApiResponse<any>> {
    const params = new URLSearchParams();
    
    if (filters.businessId) params.append('businessId', filters.businessId);
    if (filters.startDate) params.append('startDate', filters.startDate);
    if (filters.endDate) params.append('endDate', filters.endDate);
    if (filters.branchId) params.append('branchId', filters.branchId);
    if (filters.method) params.append('method', filters.method);

    const endpoint = `/payments/report${params.toString() ? `?${params.toString()}` : ''}`;
    return this.requestWithAuth<any>(endpoint);
  }

  // Businesses
  async getBusinesses(): Promise<ApiResponse<Business[]>> {
    return this.requestWithAuth<Business[]>('/businesses');
  }

  async createBusiness(data: { name: string }): Promise<ApiResponse<Business>> {
    return this.requestWithAuth<Business>('/businesses', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async deleteBusiness(id: string): Promise<ApiResponse<{ id: string }>> {
    return this.requestWithAuth<{ id: string }>(`/businesses/${id}`, {
      method: 'DELETE',
    });
  }

  async updateBusiness(id: string, data: { name?: string; logo?: string | null }): Promise<ApiResponse<{ id: string; name?: string; logo?: string | null }>> {
    return this.requestWithAuth<{ id: string; name?: string; logo?: string | null }>(`/businesses/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  // Uploads
  async uploadImage(
    file: File,
    folder: 'clients' | 'products' | 'machines' | 'businesses',
    businessId?: string,
  ): Promise<{
    success: boolean;
    data?: { url: string; publicId: string; width?: number; height?: number };
    error?: { code: number; message: string };
  }> {
    const token = await this.getAuthToken();
    if (!token) throw new Error('No authentication token available');

    const formData = new FormData();
    formData.append('file', file);
    formData.append('folder', folder);
    if (businessId) formData.append('businessId', businessId);

    const response = await fetch(`${this.baseURL}/uploads`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${token}` },
      body: formData,
    });

    const payload = await response.json().catch(() => ({}));
    if (!response.ok || !payload?.success) {
      return {
        success: false,
        error: {
          code: response.status,
          message: payload?.error?.message || 'No se pudo subir la imagen',
        },
      };
    }
    return payload;
  }

  // Branches
  async getBranches(businessId: string): Promise<ApiResponse<Branch[]>> {
    return this.requestWithAuth<Branch[]>(`/branches?businessId=${businessId}`);
  }

  async createBranch(data: BranchFormData): Promise<ApiResponse<Branch>> {
    return this.requestWithAuth<Branch>('/branches', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateBranch(id: string, data: Partial<BranchFormData>): Promise<ApiResponse<Branch>> {
    return this.requestWithAuth<Branch>(`/branches/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deleteBranch(id: string): Promise<ApiResponse<{ id: string }>> {
    return this.requestWithAuth<{ id: string }>(`/branches/${id}`, {
      method: 'DELETE',
    });
  }

  // Reports
  async getIncomeDailyReport(startDate: string, endDate: string, branchId?: string, businessId?: string): Promise<ApiResponse<{ totalPeriod: number; daily: IncomeDailyReport[] }>> {
    const params = new URLSearchParams();
    params.append('startDate', startDate);
    params.append('endDate', endDate);
    if (branchId) params.append('branchId', branchId);
    if (businessId) params.append('businessId', businessId);

    const endpoint = `/reports/income/daily?${params.toString()}`;
    return this.requestWithAuth<{ totalPeriod: number; daily: IncomeDailyReport[] }>(endpoint);
  }

  async getIncomeByMethodReport(startDate?: string, endDate?: string, branchId?: string, businessId?: string): Promise<ApiResponse<IncomeByMethodReport>> {
    const params = new URLSearchParams();
    if (startDate) params.append('startDate', startDate);
    if (endDate) params.append('endDate', endDate);
    if (branchId) params.append('branchId', branchId);
    if (businessId) params.append('businessId', businessId);

    const endpoint = `/reports/income/by-method${params.toString() ? `?${params.toString()}` : ''}`;
    return this.requestWithAuth<IncomeByMethodReport>(endpoint);
  }

  // Membership Plans
  async getMembershipPlans(businessId: string): Promise<ApiResponse<MembershipPlan[]>> {
    return this.requestWithAuth<MembershipPlan[]>(`/membership-plans/${businessId}`);
  }

  async getPlans(params: { businessId?: string; isActive?: boolean }): Promise<ApiResponse<MembershipPlan[]>> {
    const searchParams = new URLSearchParams();
    if (params.businessId) searchParams.append('businessId', params.businessId);
    if (params.isActive !== undefined) searchParams.append('isActive', String(params.isActive));
    const endpoint = `/plans${searchParams.toString() ? `?${searchParams.toString()}` : ''}`;
    return this.requestWithAuth<MembershipPlan[]>(endpoint);
  }

  async getPlan(id: string): Promise<ApiResponse<MembershipPlan>> {
    return this.requestWithAuth<MembershipPlan>(`/plans/${id}`);
  }

  async createPlan(data: PlanFormData): Promise<ApiResponse<MembershipPlan>> {
    return this.requestWithAuth<MembershipPlan>('/plans', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updatePlan(id: string, data: Partial<PlanFormData>): Promise<ApiResponse<MembershipPlan>> {
    return this.requestWithAuth<MembershipPlan>(`/plans/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deletePlan(id: string): Promise<ApiResponse<{ id: string }>> {
    return this.requestWithAuth<{ id: string }>(`/plans/${id}`, {
      method: 'DELETE',
    });
  }

  // Payment Accounts
  async getPaymentAccounts(params: { businessId?: string; type?: string; isActive?: boolean }): Promise<ApiResponse<PaymentAccount[]>> {
    const searchParams = new URLSearchParams();
    if (params.businessId) searchParams.append('businessId', params.businessId);
    if (params.type) searchParams.append('type', params.type);
    if (params.isActive !== undefined) searchParams.append('isActive', String(params.isActive));
    const endpoint = `/payment-accounts${searchParams.toString() ? `?${searchParams.toString()}` : ''}`;
    return this.requestWithAuth<PaymentAccount[]>(endpoint);
  }

  async getPaymentAccount(id: string): Promise<ApiResponse<PaymentAccount>> {
    return this.requestWithAuth<PaymentAccount>(`/payment-accounts/${id}`);
  }

  async createPaymentAccount(data: PaymentAccountFormData): Promise<ApiResponse<PaymentAccount>> {
    return this.requestWithAuth<PaymentAccount>('/payment-accounts', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updatePaymentAccount(id: string, data: Partial<PaymentAccountFormData>): Promise<ApiResponse<PaymentAccount>> {
    return this.requestWithAuth<PaymentAccount>(`/payment-accounts/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deletePaymentAccount(id: string): Promise<ApiResponse<{ id: string }>> {
    return this.requestWithAuth<{ id: string }>(`/payment-accounts/${id}`, {
      method: 'DELETE',
    });
  }

  // Users
  async getUsers(params: { businessId?: string; isActive?: boolean } = {}): Promise<ApiResponse<User[]>> {
    const searchParams = new URLSearchParams();
    if (params.businessId) searchParams.append('businessId', params.businessId);
    if (params.isActive !== undefined) searchParams.append('isActive', String(params.isActive));
    const endpoint = `/users${searchParams.toString() ? `?${searchParams.toString()}` : ''}`;
    return this.requestWithAuth<User[]>(endpoint);
  }

  async getUser(id: string): Promise<ApiResponse<User>> {
    return this.requestWithAuth<User>(`/users/${id}`);
  }

  async createUser(data: UserFormData): Promise<ApiResponse<User>> {
    return this.requestWithAuth<User>('/users', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateUser(id: string, data: Partial<UserFormData>): Promise<ApiResponse<User>> {
    return this.requestWithAuth<User>(`/users/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deleteUser(id: string): Promise<ApiResponse<{ id: string; message: string }>> {
    return this.requestWithAuth<{ id: string; message: string }>(`/users/${id}`, {
      method: 'DELETE',
    });
  }

  // Invitations
  async createInvitation(data: { email: string; name?: string; role: UserRole; businessId?: string; branchId?: string }): Promise<ApiResponse<{
    invitationId: string;
    token: string;
    email: string;
    role: string;
    name?: string;
    expiresAt: string;
    invitationLink: string;
  }>> {
    return this.requestWithAuth('/invitations', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async validateInvitation(token: string): Promise<ApiResponse<{
    valid: boolean;
    email: string;
    role: string;
    name?: string;
    businessId?: string;
    branchId?: string;
    businessName?: string;
    invitedByName: string;
    requiresOnboarding: boolean;
  }>> {
    return this.request<{
    valid: boolean;
    email: string;
    role: string;
    name?: string;
    businessId?: string;
    branchId?: string;
    businessName?: string;
    invitedByName: string;
    requiresOnboarding: boolean;
  }>(`/invitations/validate/${token}`);
  }

  async acceptInvitation(token: string, uid: string, name?: string): Promise<ApiResponse<{
    userId: string;
    email: string;
    role: string;
    name?: string;
    businessId?: string;
    branchId?: string;
  }>> {
    return this.requestWithAuth('/invitations/accept', {
      method: 'POST',
      body: JSON.stringify({ token, uid, name }),
    });
  }

  // Exchange Rate
  async getExchangeRate(): Promise<ApiResponse<{ rate: number; currency: string; source: string; cached: boolean }>> {
    return this.request<{ rate: number; currency: string; source: string; cached: boolean }>('/exchange-rate');
  }

  // Machines
  async getMachines(filters: MachineFilters = {}): Promise<ApiResponse<Machine[]>> {
    const params = new URLSearchParams();
    if (filters.businessId) params.append('businessId', filters.businessId);
    if (filters.branchId) params.append('branchId', filters.branchId);
    if (filters.kind) params.append('kind', filters.kind);
    if (filters.category) params.append('category', filters.category);
    if (filters.status) params.append('status', filters.status);
    if (filters.search) params.append('search', filters.search);
    if (filters.page) params.append('page', filters.page.toString());
    if (filters.limit) params.append('limit', filters.limit.toString());
    const endpoint = `/machines${params.toString() ? `?${params.toString()}` : ''}`;
    return this.requestWithAuth<Machine[]>(endpoint);
  }

  async getMachine(id: string): Promise<ApiResponse<Machine>> {
    return this.requestWithAuth<Machine>(`/machines/${id}`);
  }

  async createMachine(data: MachineFormData): Promise<ApiResponse<Machine>> {
    return this.requestWithAuth<Machine>('/machines', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateMachine(id: string, data: Partial<MachineFormData>): Promise<ApiResponse<Machine>> {
    return this.requestWithAuth<Machine>(`/machines/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deleteMachine(id: string): Promise<ApiResponse<{ id: string }>> {
    return this.requestWithAuth<{ id: string }>(`/machines/${id}`, {
      method: 'DELETE',
    });
  }

  async getMachinesSummary(params: { businessId?: string; branchId?: string } = {}): Promise<ApiResponse<MachinesSummary>> {
    const searchParams = new URLSearchParams();
    if (params.businessId) searchParams.append('businessId', params.businessId);
    if (params.branchId) searchParams.append('branchId', params.branchId);
    const endpoint = `/machines/summary${searchParams.toString() ? `?${searchParams.toString()}` : ''}`;
    return this.requestWithAuth<MachinesSummary>(endpoint);
  }

  async getMachineMaintenance(id: string, params: { page?: number; limit?: number } = {}): Promise<ApiResponse<MachineMaintenance[]>> {
    const searchParams = new URLSearchParams();
    if (params.page) searchParams.append('page', params.page.toString());
    if (params.limit) searchParams.append('limit', params.limit.toString());
    const endpoint = `/machines/${id}/maintenance${searchParams.toString() ? `?${searchParams.toString()}` : ''}`;
    return this.requestWithAuth<MachineMaintenance[]>(endpoint);
  }

  async addMachineMaintenance(id: string, data: MachineMaintenanceFormData): Promise<ApiResponse<MachineMaintenance>> {
    return this.requestWithAuth<MachineMaintenance>(`/machines/${id}/maintenance`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  // Expenses (Servicios)
  async getExpenses(filters: ExpenseFilters = {}): Promise<ApiResponse<Expense[]>> {
    const params = new URLSearchParams();
    if (filters.businessId) params.append('businessId', filters.businessId);
    if (filters.branchId) params.append('branchId', filters.branchId);
    if (filters.category) params.append('category', filters.category);
    if (filters.startDate) params.append('startDate', filters.startDate);
    if (filters.endDate) params.append('endDate', filters.endDate);
    if (filters.search) params.append('search', filters.search);
    if (filters.page) params.append('page', filters.page.toString());
    if (filters.limit) params.append('limit', filters.limit.toString());
    const endpoint = `/expenses${params.toString() ? `?${params.toString()}` : ''}`;
    return this.requestWithAuth<Expense[]>(endpoint);
  }

  async createExpense(data: ExpenseFormData): Promise<ApiResponse<Expense>> {
    return this.requestWithAuth<Expense>('/expenses', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateExpense(id: string, data: Partial<ExpenseFormData>): Promise<ApiResponse<Expense>> {
    return this.requestWithAuth<Expense>(`/expenses/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deleteExpense(id: string): Promise<ApiResponse<{ id: string }>> {
    return this.requestWithAuth<{ id: string }>(`/expenses/${id}`, {
      method: 'DELETE',
    });
  }

  async getExpensesSummary(params: { businessId?: string; branchId?: string } = {}): Promise<ApiResponse<ExpenseSummary>> {
    const searchParams = new URLSearchParams();
    if (params.businessId) searchParams.append('businessId', params.businessId);
    if (params.branchId) searchParams.append('branchId', params.branchId);
    const endpoint = `/expenses/summary${searchParams.toString() ? `?${searchParams.toString()}` : ''}`;
    return this.requestWithAuth<ExpenseSummary>(endpoint);
  }

  async getExpensesReport(startDate?: string, endDate?: string, branchId?: string, businessId?: string): Promise<ApiResponse<ServiceReport>> {
    const searchParams = new URLSearchParams();
    if (startDate) searchParams.append('startDate', startDate);
    if (endDate) searchParams.append('endDate', endDate);
    if (branchId) searchParams.append('branchId', branchId);
    if (businessId) searchParams.append('businessId', businessId);
    const endpoint = `/expenses/report${searchParams.toString() ? `?${searchParams.toString()}` : ''}`;
    return this.requestWithAuth<ServiceReport>(endpoint);
  }

  // Products (Productos e Inventario)
  async getProducts(filters: ProductFilters = {}): Promise<ApiResponse<Product[]>> {
    const params = new URLSearchParams();
    if (filters.businessId) params.append('businessId', filters.businessId);
    if (filters.branchId) params.append('branchId', filters.branchId);
    if (filters.category) params.append('category', filters.category);
    if (filters.lowStock) params.append('lowStock', 'true');
    if (filters.search) params.append('search', filters.search);
    if (filters.page) params.append('page', filters.page.toString());
    if (filters.limit) params.append('limit', filters.limit.toString());
    const endpoint = `/products${params.toString() ? `?${params.toString()}` : ''}`;
    return this.requestWithAuth<Product[]>(endpoint);
  }

  async getProduct(id: string): Promise<ApiResponse<Product>> {
    return this.requestWithAuth<Product>(`/products/${id}`);
  }

  async createProduct(data: ProductFormData): Promise<ApiResponse<Product>> {
    return this.requestWithAuth<Product>('/products', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async updateProduct(id: string, data: Partial<ProductFormData>): Promise<ApiResponse<Product>> {
    return this.requestWithAuth<Product>(`/products/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  }

  async deleteProduct(id: string): Promise<ApiResponse<{ id: string }>> {
    return this.requestWithAuth<{ id: string }>(`/products/${id}`, {
      method: 'DELETE',
    });
  }

  async getProductsSummary(params: { businessId?: string; branchId?: string } = {}): Promise<ApiResponse<ProductSummary>> {
    const searchParams = new URLSearchParams();
    if (params.businessId) searchParams.append('businessId', params.businessId);
    if (params.branchId) searchParams.append('branchId', params.branchId);
    const endpoint = `/products/summary${searchParams.toString() ? `?${searchParams.toString()}` : ''}`;
    return this.requestWithAuth<ProductSummary>(endpoint);
  }

  async getProductsReport(startDate?: string, endDate?: string, branchId?: string, businessId?: string): Promise<ApiResponse<ProductReport>> {
    const searchParams = new URLSearchParams();
    if (startDate) searchParams.append('startDate', startDate);
    if (endDate) searchParams.append('endDate', endDate);
    if (branchId) searchParams.append('branchId', branchId);
    if (businessId) searchParams.append('businessId', businessId);
    const endpoint = `/products/report${searchParams.toString() ? `?${searchParams.toString()}` : ''}`;
    return this.requestWithAuth<ProductReport>(endpoint);
  }

  async getProductMovements(id: string, params: { page?: number; limit?: number } = {}): Promise<ApiResponse<ProductMovement[]>> {
    const searchParams = new URLSearchParams();
    if (params.page) searchParams.append('page', params.page.toString());
    if (params.limit) searchParams.append('limit', params.limit.toString());
    const endpoint = `/products/${id}/movements${searchParams.toString() ? `?${searchParams.toString()}` : ''}`;
    return this.requestWithAuth<ProductMovement[]>(endpoint);
  }

  async createProductMovement(id: string, data: ProductMovementFormData): Promise<ApiResponse<ProductMovement>> {
    return this.requestWithAuth<ProductMovement>(`/products/${id}/movement`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  // Sales (Punto de Venta)
  async createSale(data: SaleCreateData): Promise<ApiResponse<Sale>> {
    return this.requestWithAuth<Sale>('/sales', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  }

  async getSales(filters: SaleFilters = {}): Promise<ApiResponse<Sale[]>> {
    const params = new URLSearchParams();
    if (filters.businessId) params.append('businessId', filters.businessId);
    if (filters.branchId) params.append('branchId', filters.branchId);
    if (filters.startDate) params.append('startDate', filters.startDate);
    if (filters.endDate) params.append('endDate', filters.endDate);
    if (filters.clientName) params.append('clientName', filters.clientName);
    if (filters.page) params.append('page', filters.page.toString());
    if (filters.limit) params.append('limit', filters.limit.toString());
    const endpoint = `/sales${params.toString() ? `?${params.toString()}` : ''}`;
    return this.requestWithAuth<Sale[]>(endpoint);
  }

  async getSale(id: string): Promise<ApiResponse<Sale>> {
    return this.requestWithAuth<Sale>(`/sales/${id}`);
  }
}

export const apiService = new ApiService();
export default apiService;
