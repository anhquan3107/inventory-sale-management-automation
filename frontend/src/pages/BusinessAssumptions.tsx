import { Box, Button, Paper, Stack, Typography } from '@mui/material'
import { ArrowForward } from '@mui/icons-material'
import { Link } from 'react-router-dom'
import { useAuth } from '../hooks/use-auth'

export default function BusinessAssumptions() {
  const { user } = useAuth()
  return (
    <Stack spacing={2.5} sx={{ maxWidth: 960, mx: 'auto' }}>
      <Box>
        <Typography variant='h5' component='h1' fontWeight={700}>Business assumptions</Typography>
        <Typography color='text.secondary'>CA_1 store · 20 selected M5 products</Typography>
      </Box>

      <Paper variant='outlined' sx={{ p: { xs: 2, md: 3 } }}>
        <Typography variant='h6' component='h2' gutterBottom>What comes from M5?</Typography>
        <Typography>This import covers 1,936 sales days, from January 29, 2011 through May 22, 2016.
          M5 records units sold per product per day and a weekly selling price. The app groups sales into
          one order per store per day and calculates revenue from units sold and the weekly price.</Typography>
        <Typography sx={{ mt: 1.5 }}>Recommendation estimates use the catalog selling price for revenue at risk
          and as a proxy for order cost and the value of stock above target.</Typography>
        <Typography sx={{ mt: 1.5 }}>Sales channel is assumed to be offline (in-store) for all M5 sales.
          M5 does not identify whether customers purchased in-store or online.</Typography>
        <Stack direction='row' spacing={1} useFlexGap flexWrap='wrap' sx={{ mt: 2 }}>
          <Button component={Link} to='/sales?tab=trends' size='small'>Browse sales trends</Button>
          {user?.role === 'admin' && (
            <Button component={Link} to='/replenishment' size='small'>Open replenishment planning</Button>
          )}
        </Stack>
        <Typography variant='body2' color='text.secondary' sx={{ mt: 1 }}>
          Use May 23, 2016 as the weekly forecast review date to train through the end of the M5 data.
          Use May 16, 2016 to forecast from the sales known at that point and start recommendations from the saved stock balance.
        </Typography>
        <Typography variant='body2' color='text.secondary' sx={{ mt: 1 }}>
          M5 recommendations use the saved May 16 stock balances. May 23 forecasts use more sales history, but the scenario has no saved stock balance for that date.
          An approved May 16 recommendation can be used to create a demo purchase order.
          Deliveries from new orders update current inventory. The saved May 16 balance stays at 271 units.
        </Typography>
      </Paper>

      <Paper variant='outlined' sx={{ p: { xs: 2, md: 3 } }}>
        <Typography variant='h6' component='h2' gutterBottom>How did we choose starting stock?</Typography>
        <Typography>On May 2, 2016, we assigned 10 units to FOODS_1_001 and 30 units to each
          of the other 19 products. These were chosen test values. M5 does not report opening stock.</Typography>
        <Typography sx={{ mt: 2 }}>The scenario assumes a two-week supplier lead time for most products
          and three weeks for FOODS_1_002.
          Stock is reviewed weekly, with a safety stock of 20 units per product. Orders start at
          10 units and use packs of 5.</Typography>
      </Paper>

      <Paper variant='outlined' sx={{ p: { xs: 2, md: 3 } }}>
        <Typography variant='h6' component='h2' gutterBottom>How much stock was left on May 16?</Typography>
        <Box component='dl' sx={{ m: 0, my: 2 }}>
          {[
            ['Opening stock', '580'],
            ['Units supplied during the simulation', '−339'],
            ['Units received in two simulated deliveries', '+30'],
            ['Units left on May 16, 2016', '271'],
          ].map(([label, value], index) => (
            <Stack key={label} direction='row' justifyContent='space-between' spacing={2}
              sx={{ py: 1, borderTop: 1, borderColor: 'divider', fontWeight: index === 3 ? 700 : 400 }}>
              <Box component='dt'>{label}</Box>
              <Box component='dd' sx={{ m: 0, fontVariantNumeric: 'tabular-nums' }}>{value}</Box>
            </Stack>
          ))}
        </Box>
        <Typography>M5 recorded 516 units sold from May 2–15. In the simulation, some products
          ran out while others still had stock. The scenario could supply 339 units, leaving 177
          it could not supply. All 516 remain in the historical sales records.</Typography>
      </Paper>

      <Button component={Link} to='/dashboard' variant='contained' endIcon={<ArrowForward />}
        sx={{ alignSelf: 'flex-start' }}>Open dashboard</Button>
    </Stack>
  )
}
