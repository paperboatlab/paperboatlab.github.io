include("data.jl")

# Compare the model with the tank level.
fig = Figure()
ax = Axis(fig[1, 1];
    title = "Step response",
    xlabel = "Time (s)",
    ylabel = "Level (cm)")

scatter!(ax, t, h;
    markersize = 6, label = "Measured")
lines!(ax, t, response(K̂, τ̂);
    linewidth = 3, label = "Fitted")
axislegend(ax; position = :rb)
display(fig);
