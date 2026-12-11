import { forecastApi } from '../api/forecast'
import ForecastForm from '../components/replenishment/ForecastForm'
import ReplenishmentWorkspace from '../components/replenishment/ReplenishmentWorkspace'

export default function Replenishment() {
  return (
    <ReplenishmentWorkspace
      title='Replenishment planning'
      description='Plan weekly stock orders using product policies and forecast demand.'
      loadCoverage={forecastApi.coverage}
      renderForecast={(props) => <ForecastForm key={props.productId} {...props} />}
    />
  )
}
