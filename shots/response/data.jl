# A tank's level after a step in the inflow at 5 s, and the first-order model fitted to it.
using JulixPlot

t = range(0, 60; length = 300)
response(K, τ) = @. K * (1 - exp(-max(t - 5, 0) / τ))
h = response(4.97, 14.2) .+ 0.05 .* sin.(37 .* t .+ cos.(11 .* t))   # the sensor's ripple

# The cost of each gain and time constant on a grid; the smallest is the fit.
J(K, τ) = sum(abs2, h .- response(K, τ))
Ks = 3.0:0.1:7.0
τs = 8.0:0.5:30.0
C = [J(K, τ) for K in Ks, τ in τs]
i = argmin(C)
K̂, τ̂ = Ks[i[1]], τs[i[2]]
