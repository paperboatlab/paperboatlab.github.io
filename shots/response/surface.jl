include("data.jl")

# How much does each gain and time constant miss by?
fig = Figure()
ax = Axis3(fig[1, 1];
    title = "Cost surface",
    xlabel = "Gain",
    ylabel = "Time constant (s)")

surface!(ax, Ks, τs, log.(C); colormap = :viridis)
display(fig);
