import { ArrowForward } from '@mui/icons-material'
import { Box, Button, Paper, Stack, Typography } from '@mui/material'
import { Link } from 'react-router-dom'
import { useAuth } from '../hooks/use-auth'

const sectionSx = { p: { xs: 2, sm: 3, lg: 4 } }

const detailListSx = {
  m: 0,
  '& > div': {
    display: 'grid',
    gridTemplateColumns: { xs: '1fr', sm: '160px minmax(0, 1fr)' },
    columnGap: 3,
    rowGap: 0.5,
    py: { xs: 1, sm: 1.5 },
    borderTop: 1,
    borderColor: 'divider',
  },
  '& dt': { fontWeight: 600 },
  '& dd': { m: 0, color: 'text.secondary' },
} as const

const salesAssumptions = [
  ['Orders', 'One order per store per day, based on M5 units sold.'],
  ['Prices', 'Weekly M5 prices for revenue. Catalog prices for revenue at risk, estimated order cost, and excess stock value.'],
  ['Channel', 'All sales assumed in-store.'],
]

const forecastDates = [
  ['May 16, 2016', 'Forecast from sales known on May 16. Recommendations use saved stock and can create demo purchase orders after approval.'],
  ['May 23, 2016', 'Forecast from the full M5 sales history. No saved stock balance.'],
]

const stockMovements = [
  ['Opening stock', '580'],
  ['Units supplied', '−339'],
  ['Received in two simulated deliveries', '+30'],
  ['Saved balance', '271 units'],
]

export default function BusinessAssumptions() {
  const { user } = useAuth()

  return (
    <Stack spacing={{ xs: 2, sm: 3 }}>
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5}
        justifyContent='space-between' alignItems={{ xs: 'flex-start', sm: 'center' }}>
        <Box>
          <Typography variant='h4' component='h1' fontWeight={700}
            sx={{ fontSize: { xs: '1.75rem', sm: '2.125rem' } }}>
            Business assumptions
          </Typography>
          <Typography color='text.secondary' sx={{ mt: 0.5 }}>
            CA_1 store · 20 M5 products
          </Typography>
        </Box>
        <Button component={Link} to='/dashboard' variant='outlined' endIcon={<ArrowForward />}>
          Open dashboard
        </Button>
      </Stack>

      <Paper component='section' variant='outlined' sx={sectionSx}>
        <Typography variant='h5' component='h2'>M5 sales data</Typography>
        <Typography color='text.secondary' sx={{ mt: 0.5, mb: 2 }}>
          1,936 sales days · Jan 29, 2011 – May 22, 2016
        </Typography>
        <Typography component='dl' sx={detailListSx}>
          {salesAssumptions.map(([label, detail]) => (
            <Box key={label}>
              <dt>{label}</dt>
              <dd>{detail}</dd>
            </Box>
          ))}
        </Typography>
        <Button component={Link} to='/sales?tab=trends' endIcon={<ArrowForward />} sx={{ mt: 0.5, px: 0 }}>
          Browse sales trends
        </Button>
      </Paper>

      <Paper component='section' variant='outlined' sx={sectionSx}>
        <Typography variant='h5' component='h2' sx={{ mb: 2 }}>Forecast review dates</Typography>
        <Typography component='dl' sx={detailListSx}>
          {forecastDates.map(([date, detail]) => (
            <Box key={date}>
              <dt>{date}</dt>
              <dd>{detail}</dd>
            </Box>
          ))}
        </Typography>
        {user?.role === 'admin' && (
          <Button component={Link} to='/replenishment' endIcon={<ArrowForward />} sx={{ mt: 0.5, px: 0 }}>
            Open replenishment planning
          </Button>
        )}
      </Paper>

      <Paper component='section' variant='outlined' sx={sectionSx}>
        <Typography variant='h5' component='h2' sx={{ mb: 2 }}>May 16 stock balance</Typography>
        <Typography component='dl' sx={{ m: 0, mb: 2 }}>
          {stockMovements.map(([label, value]) => (
            <Stack key={label} direction='row' justifyContent='space-between' spacing={2}
              sx={{
                px: 1.5,
                py: 1,
                '&:last-child': { bgcolor: 'action.hover', borderRadius: 1, fontWeight: 700 },
              }}>
              <dt>{label}</dt>
              <Box component='dd' sx={{ m: 0, whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>
                {value}
              </Box>
            </Stack>
          ))}
        </Typography>
        <Typography color='text.secondary'>
          May 2–15 demand was 516 units, with 177 unfilled in the simulation. All 516 stay in sales history.
        </Typography>
        <Typography color='text.secondary' sx={{ mt: 0.75 }}>
          New deliveries update current inventory. The saved balance stays fixed.
        </Typography>
      </Paper>
    </Stack>
  )
}
