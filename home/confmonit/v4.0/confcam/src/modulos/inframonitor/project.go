package inframonitor

// ProjectLinear estima o próximo ponto. Menos de três amostras não produz número.
func ProjectLinear(values []float64) (float64, bool) {
	if len(values) < 3 {
		return 0, false
	}
	n := float64(len(values))
	var sumX, sumY, sumXY, sumXX float64
	for i, y := range values {
		x := float64(i)
		sumX += x
		sumY += y
		sumXY += x * y
		sumXX += x * x
	}
	denom := n*sumXX - sumX*sumX
	if denom == 0 {
		return 0, false
	}
	slope := (n*sumXY - sumX*sumY) / denom
	intercept := (sumY - slope*sumX) / n
	return intercept + slope*n, true
}
