# The measured figure eight over the planned one.
using JulixPlot
set_theme!(theme_default())

flight = joinpath(get(ENV, "PAPERBOAT_PROJECT", dirname(@__DIR__)), "data", "flight.csv")
rows = [parse.(Float64, split(line, ',')) for line in readlines(flight)[2:end]]
filter!(r -> 3 <= r[1] <= 15, rows)
t, east, north, east_ref, north_ref = (getindex.(rows, j) for j in (1, 2, 3, 5, 6))

fig = Figure(size=(820, 460), fontsize=18)
ax = Axis(fig[1, 1], title="Figure eight", xlabel="East (m)", ylabel="North (m)")
lines!(ax, east_ref, north_ref, color="#754bbd", linewidth=8)
lines!(ax, east, north, color="#2b86a8", linewidth=4)
fig
