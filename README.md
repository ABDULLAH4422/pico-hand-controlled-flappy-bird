# Pico Hand-Controlled Flappy Bird

Play Flappy Bird with your hand. A Raspberry Pi Pico reads an HC-SR04 ultrasonic sensor and sends the hand distance to a Python game over USB serial. The further your hand, the higher the bird.

<img width="595" height="847" alt="image" src="https://github.com/user-attachments/assets/636712cc-96cd-41a0-8e4e-9b4c65f817c4" />




## How it works
```
Hand ─► HC-SR04 ─► Raspberry Pi Pico ──USB serial──► Python (pygame) ─► bird height
```
1. The Pico triggers the sensor about every 30 ms and prints the distance in cm.
2. The game reads the serial data and removes spikes with a median filter.
3. The result is smoothed, then mapped to the bird's height on screen.
4. Further hand = higher bird. The game draws the bird, pipes, parallax background and score.

## Components
- Raspberry Pi Pico
- HC-SR04 ultrasonic sensor
- 2 × 2.2 kΩ resistors (voltage divider for Echo)
- Breadboard and jumper wires
- USB cable and a Windows/Mac/Linux computer with Python 3

## Wiring

| HC-SR04 | Pico |
|---|---|
| VCC | Pin 40 (VBUS, 5V) |
| GND | GND |
| Trig | GP3 |
| Echo | GP2 (through voltage divider) |

**Voltage divider:** Echo outputs 5V but the Pico GPIO is 3.3V only, so Echo goes through two resistors in series to GND, and GP2 connects to the middle point.

<img width="640" height="640" alt="image" src="https://github.com/user-attachments/assets/1765fdb6-101d-4910-88e0-3228258da817" />

## Setup

### 1. Pico
1. Install Arduino IDE and add this URL in Preferences, Additional Boards Manager URLs:
   `https://github.com/earlephilhower/arduino-pico/releases/download/global/package_rp2040_index.json`
2. Install **Raspberry Pi Pico/RP2040** in Boards Manager.
3. Select **Raspberry Pi Pico**, open `pico_distance_sender/pico_distance_sender.ino`, and upload.
4. **Close the Serial Monitor** (only one program can use the port).

### 2. Game
```
pip install -r requirements.txt
```
Edit `PORT` at the top of `game/flappy.py` to your Pico's port (for example `COM9`, or `/dev/ttyACM0` on Linux), then run:
```
python game/flappy.py
```

## Controls
- Move your hand **5 to 35 cm** above the sensor
- **SPACE**: start or restart
- **ESC**: quit
- If the Pico isn't found, the game falls back to **mouse control** for testing

## Settings (top of `flappy.py`)

| Setting | Effect |
|---|---|
| `NEAR, FAR` | Hand range in cm. A smaller range is more sensitive |
| `SMOOTH` | How quickly the bird follows your hand |
| `FILTER_N` | Median filter size, which removes spikes |
| `DIST_EMA` | Distance smoothing. Lower is smoother |

## Troubleshooting
- **Access is denied on COM port:** close the Arduino Serial Monitor.
- **Bird jumps around:** use a flat palm, keep the area in front of the sensor clear, and raise `FILTER_N`.
- **Wrong port:** check **Tools → Port** in Arduino IDE or Device Manager.

## What I learned
- Reading an ultrasonic sensor and converting echo time to distance
- Reducing 5V to 3.3V safely with a voltage divider
- Serial communication between a microcontroller and Python
- Filtering noisy sensor data (median filter and smoothing)
- Building a game loop and graphics with pygame

## Future improvements
- Sound effects and a saved high score
- Difficulty levels (narrower gaps as the score rises)
- Wireless version using a Pico W

## Related
- [Pico adjustable distance alert](https://github.com/<your-username>/pico-adjustable-distance-alert)
- [Pico ultrasonic proximity alert](https://github.com/<your-username>/pico-ultrasonic-proximity-alert)
