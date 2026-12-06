import React, { Suspense } from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate } from 'react-router-dom';
import * as Sentry from '@sentry/react';
import { Toaster } from 'react-hot-toast';

// Components
import { Layout } from '@/components/Layout';
import { ProtectedRoute } from '@/components/ProtectedRoute';
import { OfflineIndicator } from '@/components/OfflineIndicator';
import { AuthProvider } from '@/hooks/useAuth';

// Pages
import { LoginPage } from '@/pages/LoginPage';
import { DashboardPage } from '@/pages/DashboardPage';
import { ClientsPage } from '@/pages/ClientsPage';
import { ClientDetailPage } from '@/pages/ClientDetailPage';
import { ClientFormPage } from '@/pages/ClientFormPage';
import { IncomeReportPage } from '@/pages/IncomeReportPage';
import { ProductReportPage } from '@/pages/ProductReportPage';
import { ServicesReportPage } from '@/pages/ServicesReportPage';
import { AttendanceReportPage } from '@/pages/AttendanceReportPage';
import { AdministrationPage } from '@/pages/AdministrationPage';
import { PlansPage } from '@/pages/PlansPage';
import { PaymentAccountsPage } from '@/pages/PaymentAccountsPage';
import { BranchesPage } from '@/pages/BranchesPage';
import { UsersPage } from '@/pages/UsersPage';
import { ReceiptsPage } from '@/pages/ReceiptsPage';
import { InvitePage } from '@/pages/InvitePage';
import { AddAdminPage } from '@/pages/AddAdminPage';
import { BusinessCreatePage } from '@/pages/BusinessCreatePage';
import { BusinessesPage } from '@/pages/BusinessesPage';
import { MyBusinessPage } from '@/pages/MyBusinessPage';
import { DataLoadPage } from '@/pages/DataLoadPage';
import { PaymentsNewPage } from '@/pages/PaymentsNewPage';
import { AttendancePage } from '@/pages/AttendancePage';
import { MachinesPage } from '@/pages/MachinesPage';
import { MachineDetailPage } from '@/pages/MachineDetailPage';
import { ExpensesPage } from '@/pages/ExpensesPage';
import { ProductsPage } from '@/pages/ProductsPage';
import { ProductDetailPage } from '@/pages/ProductDetailPage';
import { PointOfSalePage } from '@/pages/PointOfSalePage';

// Loading component
const LoadingSpinner = () => (
  <div className="min-h-screen flex items-center justify-center bg-gray-50">
    <div className="flex flex-col items-center space-y-4">
      <div className="loading-spinner h-12 w-12"></div>
      <p className="text-gray-600">Cargando...</p>
    </div>
  </div>
);

const SentryRoutes = Sentry.wrapReactRouterRouting(Routes);

const App: React.FC = () => {
  return (
    <AuthProvider>
      <Router>
        <div className="App">
        <SentryRoutes>
          {/* Public routes */}
          <Route path="/login" element={<LoginPage />} />
          <Route path="/invite/:token" element={<InvitePage />} />
          <Route path="/invite" element={<InvitePage />} />
          
          {/* Protected routes */}
          <Route path="/" element={
            <ProtectedRoute>
              <Layout />
            </ProtectedRoute>
          }>
            {/* Default redirect */}
            <Route index element={<Navigate to="/dashboard" replace />} />
            
            {/* Dashboard */}
            <Route path="dashboard" element={
              <Suspense fallback={<LoadingSpinner />}>
                <DashboardPage />
              </Suspense>
            } />
            
            {/* Clients */}
            <Route path="clients" element={
              <Suspense fallback={<LoadingSpinner />}>
                <ClientsPage />
              </Suspense>
            } />
            <Route path="clients/:id" element={
              <Suspense fallback={<LoadingSpinner />}>
                <ClientDetailPage />
              </Suspense>
            } />
            <Route path="clients/new" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <ClientFormPage />
                </Suspense>
              </ProtectedRoute>
            } />
            <Route path="clients/:id/edit" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <ClientFormPage />
                </Suspense>
              </ProtectedRoute>
            } />

            {/* Machines */}
            <Route path="machines" element={
              <Suspense fallback={<LoadingSpinner />}>
                <MachinesPage />
              </Suspense>
            } />
            <Route path="machines/:id" element={
              <Suspense fallback={<LoadingSpinner />}>
                <MachineDetailPage />
              </Suspense>
            } />

            {/* Expenses (Servicios) */}
            <Route path="expenses" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <ExpensesPage />
                </Suspense>
              </ProtectedRoute>
            } />

            {/* Point of Sale (Caja — cashier+) */}
            <Route path="pos" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin', 'cashier']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <PointOfSalePage />
                </Suspense>
              </ProtectedRoute>
            } />

            {/* Products (Inventario — lectura para todos los roles) */}
            <Route path="products" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin', 'cashier', 'trainer']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <ProductsPage />
                </Suspense>
              </ProtectedRoute>
            } />
            <Route path="products/:id" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin', 'cashier', 'trainer']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <ProductDetailPage />
                </Suspense>
              </ProtectedRoute>
            } />

            {/* Payments */}
            <Route path="payments/new" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin', 'cashier']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <PaymentsNewPage />
                </Suspense>
              </ProtectedRoute>
            } />
            
            {/* Attendance */}
            <Route path="attendance" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin', 'cashier', 'trainer']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <AttendancePage />
                </Suspense>
              </ProtectedRoute>
            } />

            {/* Reports */}
            <Route path="reports/income" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <IncomeReportPage />
                </Suspense>
              </ProtectedRoute>
            } />
            <Route path="reports/products" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <ProductReportPage />
                </Suspense>
              </ProtectedRoute>
            } />
            <Route path="reports/services" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <ServicesReportPage />
                </Suspense>
              </ProtectedRoute>
            } />
            <Route path="reports/attendance" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin', 'cashier', 'trainer']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <AttendanceReportPage />
                </Suspense>
              </ProtectedRoute>
            } />
            
            {/* Administration */}
            <Route path="admin" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <AdministrationPage />
                </Suspense>
              </ProtectedRoute>
            } />
            <Route path="businesses" element={
              <ProtectedRoute requiredRoles={['super_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <BusinessesPage />
                </Suspense>
              </ProtectedRoute>
            } />
            <Route path="business" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <MyBusinessPage />
                </Suspense>
              </ProtectedRoute>
            } />
            <Route path="admin/businesses/create" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <BusinessCreatePage />
                </Suspense>
              </ProtectedRoute>
            } />
            <Route path="admin/data-load" element={
              <ProtectedRoute requiredRoles={['super_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <DataLoadPage />
                </Suspense>
              </ProtectedRoute>
            } />

            {/* Admin sub-pages - top level routes for better mobile UX */}
            <Route path="plans" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <PlansPage />
                </Suspense>
              </ProtectedRoute>
            } />
            <Route path="payment-accounts" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <PaymentAccountsPage />
                </Suspense>
              </ProtectedRoute>
            } />
            <Route path="receipts" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <ReceiptsPage />
                </Suspense>
              </ProtectedRoute>
            } />
            <Route path="branches" element={
              <ProtectedRoute requiredRoles={['super_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <BranchesPage />
                </Suspense>
              </ProtectedRoute>
            } />
<Route path="users" element={
              <ProtectedRoute requiredRoles={['super_admin', 'admin', 'branch_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <UsersPage />
                </Suspense>
              </ProtectedRoute>
            } />
            <Route path="add-admin" element={
              <ProtectedRoute requiredRoles={['super_admin']}>
                <Suspense fallback={<LoadingSpinner />}>
                  <AddAdminPage />
                </Suspense>
              </ProtectedRoute>
            } />
            
            {/* Catch all */}
            <Route path="*" element={
              <div className="min-h-screen flex items-center justify-center bg-gray-50">
                <div className="text-center">
                  <h1 className="text-2xl font-bold text-gray-900 mb-2">Página no encontrada</h1>
                  <p className="text-gray-600 mb-6">
                    La página que estás buscando no existe.
                  </p>
                  <button
                    onClick={() => window.history.back()}
                    className="btn btn-primary"
                  >
                    Volver
                  </button>
                </div>
              </div>
            } />
          </Route>
        </SentryRoutes>
        
        {/* Global components */}
        <OfflineIndicator />
        <Toaster 
          position="top-right"
          toastOptions={{
            duration: 4000,
            style: {
              background: '#363636',
              color: '#fff',
            },
            success: {
              duration: 3000,
              iconTheme: {
                primary: '#4ade80',
                secondary: '#ffffff',
              },
            },
            error: {
              duration: 5000,
            },
          }}
        />
      </div>
    </Router>
    </AuthProvider>
  );
};

export default App;
