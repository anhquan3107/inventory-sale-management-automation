import ExceptionWorkspace from '../components/replenishment/ExceptionWorkspace'
import ReplenishmentWorkspace from '../components/replenishment/ReplenishmentWorkspace'
import SavedForecastForm from '../components/replenishment/SavedForecastForm'

export default function Decision() {
  return (
    <ReplenishmentWorkspace
      title='Inventory decisions'
      description='Review projected shortages and decide how much to replenish.'
      renderForecast={({ productId, protectionWeeks, forecast, onForecast }) => (
        <SavedForecastForm
          key={productId}
          productId={productId}
          protectionWeeks={protectionWeeks}
          forecast={forecast}
          onForecast={onForecast}
        />
      )}
      renderExceptionQueue={({ lastGenerated, reviewedCount, onOpen }) => {
        const scope = lastGenerated && {
          run_id: lastGenerated.snapshot.request.run_id,
          mode: lastGenerated.snapshot.mode,
        }
        return (
          <ExceptionWorkspace
            key={scope && `${scope.run_id}:${scope.mode}`}
            initialScope={scope}
            refreshKey={`${lastGenerated?.id}:${reviewedCount}`}
            onOpen={onOpen}
          />
        )
      }}
    />
  )
}
