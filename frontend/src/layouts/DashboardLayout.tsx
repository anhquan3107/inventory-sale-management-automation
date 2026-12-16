import { useState } from 'react'
import { Box, Toolbar } from '@mui/material'
import { Outlet } from 'react-router-dom'
import Sidebar from '../components/layout/Sidebar'
import TopBar from '../components/layout/TopBar'
import { pagePadding } from './page-spacing'

const DashboardLayout = () => {
  const [mobileOpen, setMobileOpen] = useState(false)

  return (
    <Box sx={{ display: 'flex', minHeight: '100vh', '--ims-sidebar-width': '240px' }}>
      <Sidebar mobileOpen={mobileOpen} onClose={() => setMobileOpen(false)} />

      <Box
        sx={{
          flexGrow: 1,
          minWidth: 0,
          display: 'flex',
          flexDirection: 'column',
          ml: 0,
        }}
      >
        <TopBar mobileOpen={mobileOpen} onOpenMenu={() => setMobileOpen(true)} />

        {/* Offset for fixed AppBar */}
        <Toolbar />

        <Box
          component='main'
          sx={{
            flexGrow: 1,
            p: pagePadding,
            backgroundColor: 'background.default',
          }}
        >
          <Box sx={{ maxWidth: 1440, mx: 'auto' }}>
            <Outlet />
          </Box>
        </Box>
      </Box>
    </Box>
  )
}

export default DashboardLayout
