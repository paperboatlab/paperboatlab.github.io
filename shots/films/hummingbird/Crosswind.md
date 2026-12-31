# The second crossing

At **9 s**, Hummingbird flies over the pad at nearly 2 m/s. A steady push from the west moves the crossing **12.50 mm east**.

![[replay/Crossing.png|The orange arm points towards motor 1. The cyan dots trace the planned route.]]

## What changed?

- [x] Fly the same [[report/01 Flight plan|figure eight]] twice.
- [x] Add 0.10 N of eastward force at 6 s in the second run.
- [ ] Check the offset at 9 s against the position gain.

## From motor commands to motion

The [[report/03 Motor drives|four drives]] turn speed commands into thrust.

## Inside the mixer

The [[report/02 Flight control|controller]] sends a thrust command and three torques. The mixer sends back one vector of four motor speeds.

![[tracking.psf#Rotor mixer]]

![[report/diagrams/Flight control.diagram.svg|The controller and its feedback paths]]

## Where does the path bend?

The two ridges show the largest errors in the [[report/04 Tracking error|still-air run]]. Height represents horizontal error in millimetres. The aircraft flies at 0.60 m throughout the turn.

## Predict the offset

At steady speed, the position loop counters the extra force. With a mass of 0.50 kg and a position gain of 16 s⁻², the expected shift is

## Measure it

Compare the [[report/04 Tracking error|baseline]] with the [[report/05 Wind test|wind run]] at the same instant.

| At the crossing | Still air | Wind step |
| --- | ---: | ---: |
| Time | 9.00 s | 9.00 s |
| East position | −2.10 mm | +10.40 mm |
| Horizontal RMS over both loops | 7.01 mm | 12.56 mm |

The two crossings are **12.50 mm** apart. The prediction holds even as the aircraft changes direction. See the [[report/05 Wind test|full wind test]] or [[report/06 Rebuild|repeat the flight]].

[[index|Hummingbird]]
