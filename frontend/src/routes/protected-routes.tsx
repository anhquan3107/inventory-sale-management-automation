import type { RouteObject } from 'react-router-dom'

import ProtectedRoute from '../components/ProtectedRoute'
import DashboardLayout from '../layouts/DashboardLayout'
import ChangePassword from '../pages/ChangePassword'
import BusinessAssumptions from '../pages/BusinessAssumptions'
import Dashboard from '../pages/Dashboard'
import Sales from '../pages/Sales'
import Inventory from '../pages/Inventory'
import Products from '../pages/Products'
import Decision from '../pages/Decision'
import Replenishment from '../pages/Replenishment'
import Purchasing from '../pages/Purchasing'
import Imports from '../pages/Imports'
import HistoricalSales from '../pages/HistoricalSales'

export const protectedRoutes: RouteObject[] = [
  {
    element: <ProtectedRoute />,
    children: [
      {
        element: <DashboardLayout />,
        children: [
          { path: '/business-assumptions', element: <BusinessAssumptions /> },
          { path: '/dashboard', element: <Dashboard /> },
          { path: '/sales', element: <Sales /> },
          { path: '/historical-sales', element: <HistoricalSales /> },
          { path: '/products', element: <Products /> },
          { path: '/inventory', element: <Inventory /> },
          { path: '/decisions', element: <Decision /> },
          { path: '/replenishment', element: <Replenishment /> },
          { path: '/purchasing', element: <Purchasing /> },
          { path: '/imports', element: <Imports /> },
        ],
      },
      {
        // Change password outside layout (full-screen, like login)
        path: '/change-password',
        element: <ChangePassword />,
      },
    ],
  },
]
