include("data.jl")

# What did the fit miss?
residual = h .- response(K̂, τ̂)
fig = Figure()
ax = Axis(fig[1, 1];
    title = "Fit residual",
    xlabel = "Time (s)",
    ylabel = "Error (cm)")

lines!(ax, t, residual;
    color = "#da705b",
    linewidth = 2)
display(fig);
