using JulixPlot
set_theme!(theme_default())
## Flight log
include("trajectory.jl")
Δx = east .- east_ref
Δy = north .- north_ref
error_mm = 1000 .* hypot.(Δx, Δy)

## Tracking error
rms = sqrt(sum(abs2, error_mm) / length(t))
peak, i = findmax(error_mm)
println("RMS   ", round(rms, digits=2), " mm")
println("Peak  ", round(peak, digits=2), " mm at ", t[i], " s")
fig = Figure(size=(820, 460), fontsize=18)
ax = Axis(fig[1, 1], title="Horizontal error",
    xlabel="Time (s)", ylabel="Error (mm)")
lines!(ax, t, error_mm, color="#7145bf", linewidth=3)
scatter!(ax, [t[i]], [], color="#be4615", markersize=12)
fig
