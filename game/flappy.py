# Hand-controlled Flappy Bird v2 (Raspberry Pi Pico + HC-SR04)
# pip install pygame pyserial
#
# New in v2: coins + gems, combo multiplier, shield and slow-mo power-ups,
# levels (faster, narrower gaps, moving pipes), hand-lost pause, sound,
# saved best score.
# v2.1: bats, rotating bars, magnet, coin rain; slow-mo is now rare.
#
# The Pico sketch must print ONE distance in cm per line (the distance-only sketch).
import math
import os
import random
import sys
from array import array
from collections import deque
from statistics import median

import pygame
import serial

# ---------------- Settings (tune these) ----------------
PORT = "COM9"            # your Pico port
BAUD = 115200
NEAR, FAR = 6, 36        # hand range in cm (far = bird high)
FILTER_N = 5             # median filter window
DIST_EMA = 0.4           # smoothing after the median (higher = faster)
SMOOTH = 0.12            # bird follow speed (lower = smoother/slower)
MAX_MOVE = 9             # max pixels per frame
HAND_TIMEOUT = 700       # ms without a reading before "Show your hand"

SOUND = True

# Difficulty
BASE_SPEED = 3.0
SPEED_PER_LEVEL = 0.3
MAX_SPEED = 5.5
BASE_GAP = 175
MIN_GAP = 125
GAP_SHRINK = 6           # pixels removed per level
PIPES_PER_LEVEL = 8
MOVING_FROM_LEVEL = 3    # pipes start drifting up/down from this level
PIPE_SPACING = 250

# Collectables / power-ups
COIN_R = 11
GEM_CHANCE = 0.12
POWERUP_CHANCE = 0.25    # per gap between pipes
# Relative chance of each power-up when one spawns (lower = rarer).
POWER_WEIGHTS = {"shield": 3, "magnet": 3, "rain": 2, "slow": 1}
SLOW_FACTOR = 0.5
SLOW_TIME = 5 * 60       # frames (5 s at 60 FPS)
MAGNET_TIME = 8 * 60     # frames
MAGNET_RANGE = 150       # pixels
MAGNET_PULL = 7.0        # pixels per frame
RAIN_COINS = 22          # coins in one coin rain
INVULN_TIME = 70         # frames of safety after the shield pops

# Hazards
BAT_FROM_LEVEL = 2
BAT_SPEED = 4.5          # pixels per frame (grows a little each level)
BAT_WARN = 70            # frames of warning arrow before a bat appears
BAT_HIT_R = 13
BAT_MIN_FRAMES, BAT_MAX_FRAMES = 420, 720   # time between bats
BAR_FROM_LEVEL = 4
BAR_CHANCE = 0.5         # chance a pipe gets a spinning bar
BAR_SPEED = 0.035        # radians per frame
BAR_LEN_FRAC = 0.24      # half the bar length, as a fraction of the gap
BAR_THICK = 10

W, H = 480, 640
GROUND_H = 80
PH = H - GROUND_H
FPS = 60
BIRD_X, R = 120, 16
PIPE_W = 70

BEST_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "flappy_best.txt")

# ---------------- Setup ----------------
pygame.mixer.pre_init(22050, -16, 1, 512)
pygame.init()
pygame.display.set_caption("Hand Flappy Bird v2")
screen = pygame.display.set_mode((W, H))
canvas = pygame.Surface((W, H))
clock = pygame.time.Clock()

font_big = pygame.font.SysFont("arial", 56, bold=True)
font_mid = pygame.font.SysFont("arial", 32, bold=True)
font_small = pygame.font.SysFont("arial", 18, bold=True)

# ---------------- Sound (generated tones, no files) ----------------
SND = {}


def make_tone(freqs, dur, vol=0.3, noise=False):
    rate = 22050
    n = int(rate * dur)
    buf = array("h")
    for i in range(n):
        env = 1 - i / n
        f = freqs[min(len(freqs) - 1, int(i / n * len(freqs)))]
        v = random.uniform(-1, 1) if noise else math.sin(2 * math.pi * f * i / rate)
        buf.append(int(v * env * vol * 32767))
    return pygame.mixer.Sound(buffer=buf.tobytes())


if SOUND:
    try:
        SND["coin"] = make_tone([988, 1319], 0.12, 0.25)
        SND["gem"] = make_tone([1319, 1568, 2093], 0.22, 0.25)
        SND["power"] = make_tone([523, 659, 784, 1047], 0.28, 0.25)
        SND["pop"] = make_tone([400, 250], 0.18, 0.3)
        SND["level"] = make_tone([523, 659, 784], 0.35, 0.25)
        SND["crash"] = make_tone([0], 0.35, 0.4, noise=True)
    except Exception as e:
        print("Sound disabled:", e)
        SND = {}


def play(name):
    s = SND.get(name)
    if s:
        s.play()


# ---------------- Serial (mouse fallback) ----------------
ser = None
try:
    ser = serial.Serial(PORT, BAUD, timeout=0)
    print("Connected to", PORT)
except Exception as e:
    print("Could not open", PORT, "->", e)
    print("Using MOUSE control instead (move the mouse up/down).")

buf = ""
dist = (NEAR + FAR) / 2
readings = deque(maxlen=FILTER_N)
got_first = False
last_data = -10_000


def read_distance():
    global buf, dist, got_first, last_data
    if ser is None:
        mx, my = pygame.mouse.get_pos()
        t = 1 - min(max(my, 0), PH) / PH
        dist = NEAR + t * (FAR - NEAR)
        last_data = pygame.time.get_ticks()
        return dist
    try:
        buf += ser.read(ser.in_waiting or 1).decode(errors="ignore")
    except Exception:
        return dist
    lines = buf.split("\n")
    buf = lines[-1]
    for ln in lines[:-1]:
        try:
            v = float(ln)
        except ValueError:
            continue
        if not (0.5 <= v <= 200):
            continue
        readings.append(v)
        m = median(readings)
        if not got_first:
            dist, got_first = m, True
        else:
            dist += DIST_EMA * (m - dist)
        last_data = pygame.time.get_ticks()
    return dist


def lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


# ---------------- Pre-rendered art ----------------
def make_sky():
    s = pygame.Surface((W, PH))
    top, bottom = (70, 160, 230), (200, 235, 250)
    for y in range(PH):
        pygame.draw.line(s, lerp(top, bottom, y / PH), (0, y), (W, y))
    return s


def make_hills(base_h, amp, color, phase):
    s = pygame.Surface((W, PH), pygame.SRCALPHA)
    for x in range(W):
        a = 2 * math.pi * x / W
        h = base_h + amp * math.sin(2 * a + phase) + amp * 0.5 * math.sin(5 * a + phase * 2)
        pygame.draw.line(s, color, (x, PH - int(h)), (x, PH))
    return s


def make_pipe_body():
    s = pygame.Surface((PIPE_W, PH))
    light, base, dark = (150, 235, 95), (95, 195, 50), (45, 120, 35)
    for c in range(PIPE_W):
        f = c / (PIPE_W - 1)
        col = lerp(light, base, f / 0.3) if f < 0.3 else lerp(base, dark, (f - 0.3) / 0.7)
        pygame.draw.line(s, col, (c, 0), (c, PH))
    pygame.draw.rect(s, (30, 80, 25), (0, 0, PIPE_W, PH), 2)
    return s


def make_pipe_cap():
    cw, ch = PIPE_W + 12, 30
    s = pygame.Surface((cw, ch))
    light, base, dark = (160, 240, 105), (100, 200, 55), (45, 120, 35)
    for c in range(cw):
        f = c / (cw - 1)
        col = lerp(light, base, f / 0.3) if f < 0.3 else lerp(base, dark, (f - 0.3) / 0.7)
        pygame.draw.line(s, col, (c, 0), (c, ch))
    pygame.draw.rect(s, (30, 80, 25), (0, 0, cw, ch), 3, border_radius=4)
    return s


def make_bird_frames():
    frames = []
    for wing in range(3):
        s = pygame.Surface((52, 44), pygame.SRCALPHA)
        pygame.draw.ellipse(s, (250, 205, 40), (4, 6, 36, 30))
        pygame.draw.ellipse(s, (190, 115, 20), (4, 6, 36, 30), 2)
        pygame.draw.ellipse(s, (255, 238, 160), (11, 22, 24, 12))
        pygame.draw.polygon(s, (230, 150, 30), [(6, 18), (0, 14), (0, 24)])
        wy = 16 + (wing - 1) * 6
        pygame.draw.ellipse(s, (240, 165, 30), (8, wy, 18, 11))
        pygame.draw.ellipse(s, (190, 115, 20), (8, wy, 18, 11), 2)
        pygame.draw.circle(s, (255, 255, 255), (32, 16), 6)
        pygame.draw.circle(s, (0, 0, 0), (34, 16), 3)
        pygame.draw.circle(s, (255, 255, 255), (35, 15), 1)
        pygame.draw.polygon(s, (245, 110, 30), [(37, 20), (50, 22), (37, 26)])
        pygame.draw.polygon(s, (215, 80, 20), [(37, 25), (48, 25), (37, 29)])
        frames.append(s)
    return frames


SKY = make_sky()
HILLS_FAR = make_hills(110, 22, (150, 210, 170, 255), 0.5)
HILLS_NEAR = make_hills(60, 18, (95, 180, 120, 255), 2.0)
PIPE_BODY = make_pipe_body()
PIPE_CAP = make_pipe_cap()
BIRD = make_bird_frames()

clouds = [[random.randint(0, W), random.randint(30, 260), random.uniform(0.7, 1.4),
           random.uniform(0.2, 0.5)] for _ in range(6)]


# ---------------- Drawing helpers ----------------
def draw_text(surf, text, font, color, center, outline=(20, 20, 20), off=2):
    base = font.render(text, True, outline)
    for dx, dy in ((-off, 0), (off, 0), (0, -off), (0, off), (off, off), (-off, -off)):
        surf.blit(base, base.get_rect(center=(center[0] + dx, center[1] + dy)))
    img = font.render(text, True, color)
    surf.blit(img, img.get_rect(center=center))


def draw_cloud(surf, x, y, k):
    layer = pygame.Surface((120, 60), pygame.SRCALPHA)
    for cx, cy, r in ((30, 35, 18), (55, 28, 24), (82, 35, 19), (55, 40, 20)):
        pygame.draw.circle(layer, (255, 255, 255, 190), (cx, cy), r)
    if k != 1:
        layer = pygame.transform.smoothscale(layer, (int(120 * k), int(60 * k)))
    surf.blit(layer, (x, y))


def draw_ground(surf, offset):
    pygame.draw.rect(surf, (222, 200, 130), (0, PH, W, GROUND_H))
    pygame.draw.rect(surf, (110, 200, 60), (0, PH, W, 16))
    for i in range(-1, W // 24 + 2):
        x = i * 24 - (offset % 24)
        pygame.draw.polygon(surf, (135, 220, 80),
                            [(x, PH), (x + 12, PH), (x + 4, PH + 16), (x - 8, PH + 16)])
    pygame.draw.line(surf, (70, 140, 40), (0, PH), (W, PH), 3)
    pygame.draw.line(surf, (190, 165, 100), (0, PH + 16), (W, PH + 16), 2)


def bar_ends(p):
    cx, cy = p.x + PIPE_W / 2, p.gy()
    ang = p.bar_phase + p.age * p.bar_speed
    half = p.gap * BAR_LEN_FRAC
    dx, dy = math.cos(ang) * half, math.sin(ang) * half
    return (cx - dx, cy - dy), (cx + dx, cy + dy)


def seg_dist(px, py, a, b):
    ax, ay = a
    bx, by = b
    vx, vy = bx - ax, by - ay
    l2 = (vx * vx + vy * vy) or 1
    t = max(0, min(1, ((px - ax) * vx + (py - ay) * vy) / l2))
    return math.hypot(px - (ax + t * vx), py - (ay + t * vy))


def draw_bar(surf, p):
    a, b = bar_ends(p)
    a, b = (int(a[0]), int(a[1])), (int(b[0]), int(b[1]))
    pygame.draw.line(surf, (90, 20, 20), a, b, BAR_THICK + 4)
    pygame.draw.line(surf, (235, 75, 60), a, b, BAR_THICK)
    pygame.draw.line(surf, (255, 170, 150), a, b, 3)
    for pt in (a, b):
        pygame.draw.circle(surf, (90, 20, 20), pt, BAR_THICK // 2 + 3)
        pygame.draw.circle(surf, (255, 200, 80), pt, BAR_THICK // 2)
    c = ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2)
    pygame.draw.circle(surf, (60, 60, 70), c, 8)
    pygame.draw.circle(surf, (200, 200, 210), c, 4)


def draw_pipes(surf, pipes):
    for p in pipes:
        gy = int(p.gy())
        top_end = gy - int(p.gap / 2)
        bot_start = gy + int(p.gap / 2)
        x = int(p.x)
        surf.blit(PIPE_BODY, (x, top_end - PH))
        surf.blit(PIPE_BODY, (x, bot_start))
        surf.blit(PIPE_CAP, (x - 6, top_end - 30))
        surf.blit(PIPE_CAP, (x - 6, bot_start))
        if p.bar:
            draw_bar(surf, p)


def draw_bat(surf, b, t_ms):
    x, y = int(b.x), int(b.y)
    wy = int(math.sin(t_ms * 0.03 + b.phase) * 12)
    body, dark = (70, 45, 100), (30, 18, 50)
    for s in (-1, 1):
        pts = [(x + s * 4, y - 3), (x + s * 16, y - 12 - wy), (x + s * 34, y - 4 - wy),
               (x + s * 27, y + 2 - wy // 2), (x + s * 21, y + 9), (x + s * 13, y + 3),
               (x + s * 7, y + 9)]
        pygame.draw.polygon(surf, body, pts)
        pygame.draw.polygon(surf, dark, pts, 2)
    pygame.draw.ellipse(surf, body, (x - 9, y - 10, 18, 22))
    pygame.draw.ellipse(surf, dark, (x - 9, y - 10, 18, 22), 2)
    for s in (-1, 1):
        pygame.draw.polygon(surf, body, [(x + s * 8, y - 7), (x + s * 6, y - 18), (x + s * 1, y - 9)])
        pygame.draw.circle(surf, (255, 70, 70), (x + s * 4, y - 3), 3)
        pygame.draw.circle(surf, (255, 255, 255), (x + s * 4 - 1, y - 4), 1)
        pygame.draw.polygon(surf, (255, 255, 255), [(x + s * 4, y + 4), (x + s * 2, y + 4), (x + s * 3, y + 9)])


def draw_bird(surf, y, move, t_ms):
    frame = BIRD[(t_ms // 90) % 3] if move < 1 else BIRD[(t_ms // 60) % 3]
    angle = max(-60, min(30, -move * 4))
    img = pygame.transform.rotozoom(frame, angle, 1)
    surf.blit(img, img.get_rect(center=(BIRD_X, int(y))))


def draw_item(surf, it, t_ms):
    x, y = int(it.x), int(it.y)
    if it.kind == "coin":
        w = max(2, int(abs(math.cos(t_ms * 0.006 + it.spin)) * COIN_R))
        pygame.draw.ellipse(surf, (190, 130, 10), (x - w - 1, y - COIN_R - 1, 2 * w + 2, 2 * COIN_R + 2))
        pygame.draw.ellipse(surf, (255, 205, 40), (x - w, y - COIN_R, 2 * w, 2 * COIN_R))
        if w > 5:
            pygame.draw.ellipse(surf, (255, 235, 130), (x - w + 3, y - COIN_R + 3, 2 * w - 6, 2 * COIN_R - 6), 2)
    elif it.kind == "gem":
        bob = int(math.sin(t_ms * 0.006 + it.spin) * 3)
        pts = [(x, y - 15 + bob), (x + 12, y + bob), (x, y + 15 + bob), (x - 12, y + bob)]
        pygame.draw.polygon(surf, (80, 220, 255), pts)
        pygame.draw.polygon(surf, (20, 110, 170), pts, 2)
        pygame.draw.line(surf, (200, 245, 255), (x - 6, y + bob), (x, y - 9 + bob), 2)
    elif it.kind == "shield":
        pygame.draw.circle(surf, (60, 130, 230), (x, y), 16)
        pygame.draw.circle(surf, (255, 255, 255), (x, y), 16, 2)
        pygame.draw.polygon(surf, (255, 255, 255),
                            [(x - 7, y - 7), (x + 7, y - 7), (x + 7, y + 1), (x, y + 9), (x - 7, y + 1)])
    elif it.kind == "slow":
        pygame.draw.circle(surf, (150, 90, 220), (x, y), 16)
        pygame.draw.circle(surf, (255, 255, 255), (x, y), 16, 2)
        pygame.draw.line(surf, (255, 255, 255), (x, y), (x, y - 8), 2)
        pygame.draw.line(surf, (255, 255, 255), (x, y), (x + 6, y + 3), 2)
    elif it.kind == "magnet":
        pygame.draw.circle(surf, (50, 55, 80), (x, y), 16)
        pygame.draw.circle(surf, (255, 255, 255), (x, y), 16, 2)
        pygame.draw.arc(surf, (230, 60, 60), (x - 9, y - 8, 18, 18), math.pi, 2 * math.pi, 5)
        pygame.draw.line(surf, (230, 60, 60), (x - 9, y + 1), (x - 9, y - 4), 5)
        pygame.draw.line(surf, (230, 60, 60), (x + 8, y + 1), (x + 8, y - 4), 5)
        pygame.draw.line(surf, (240, 240, 250), (x - 9, y - 4), (x - 9, y - 9), 5)
        pygame.draw.line(surf, (240, 240, 250), (x + 8, y - 4), (x + 8, y - 9), 5)
    elif it.kind == "rain":
        pygame.draw.circle(surf, (70, 150, 230), (x, y), 16)
        pygame.draw.circle(surf, (255, 255, 255), (x, y), 16, 2)
        for dx, dy in ((-6, -4), (5, 0), (-1, 7)):
            pygame.draw.circle(surf, (255, 215, 60), (x + dx, y + dy), 4)
            pygame.draw.circle(surf, (190, 130, 10), (x + dx, y + dy), 4, 1)


def draw_hud_meter(surf, d):
    """Small bar showing where your hand is within the range."""
    t = (min(max(d, NEAR), FAR) - NEAR) / (FAR - NEAR)
    x, y0, h = W - 28, 120, 200
    pygame.draw.rect(surf, (30, 40, 60), (x, y0, 12, h), border_radius=6)
    pygame.draw.rect(surf, (255, 255, 255), (x, y0, 12, h), 2, border_radius=6)
    ky = y0 + h - int(t * h)
    pygame.draw.circle(surf, (255, 90, 60), (x + 6, ky), 9)
    pygame.draw.circle(surf, (255, 255, 255), (x + 6, ky), 9, 2)
    label = font_small.render(f"{d:4.1f} cm", True, (255, 255, 255))
    surf.blit(label, (W - label.get_width() - 10, y0 + h + 8))


# ---------------- Game objects ----------------
class Pipe:
    def __init__(self, x, level):
        self.x = float(x)
        self.gap = max(MIN_GAP, BASE_GAP - GAP_SHRINK * (level - 1))
        self.amp = 0
        if level >= MOVING_FROM_LEVEL:
            self.amp = min(55, 15 + 8 * (level - MOVING_FROM_LEVEL))
        margin = self.gap // 2 + 40 + self.amp
        self.base = random.randint(margin, PH - margin)
        self.phase = random.uniform(0, 6.28)
        self.freq = random.uniform(0.02, 0.035)
        self.age = 0.0
        self.passed = False
        self.bar = level >= BAR_FROM_LEVEL and random.random() < BAR_CHANCE
        self.bar_speed = random.choice((-1, 1)) * BAR_SPEED * random.uniform(0.85, 1.25)
        self.bar_phase = random.uniform(0, 6.28)

    def gy(self):
        return self.base + self.amp * math.sin(self.phase + self.age * self.freq)


class Item:
    def __init__(self, x, y, kind, pipe=None, off=0.0, vy=0.0, rain=False):
        self.x, self.y, self.kind = x, y, kind
        self.pipe, self.off = pipe, off
        self.vy, self.rain = vy, rain
        self.spin = random.uniform(0, 6.28)
        self.taken = False
        if pipe:
            self.sync()

    def sync(self):
        self.x = self.pipe.x + PIPE_W / 2
        self.y = self.pipe.gy() + self.off

    def update(self, speed, slowf=1.0):
        if self.pipe:
            self.sync()
        else:
            self.x -= speed
            if self.vy:
                self.y = min(self.y + self.vy * slowf, PH - COIN_R - 6)


class Bat:
    def __init__(self, y):
        self.x = W + 30
        self.base_y = y
        self.y = y
        self.phase = random.uniform(0, 6.28)
        self.age = 0.0
        self.dead = False

    def update(self, vx, slowf):
        self.x -= vx * slowf
        self.age += slowf
        self.y = self.base_y + 18 * math.sin(self.phase + self.age * 0.09)


# ---------------- Game state ----------------
def load_best():
    try:
        with open(BEST_FILE) as f:
            return int(f.read().strip())
    except Exception:
        return 0


def save_best(v):
    try:
        with open(BEST_FILE, "w") as f:
            f.write(str(v))
    except Exception:
        pass


state = "start"           # start, play, dead
bird_y, move = PH / 2, 0.0
pipes, items = [], []
points = pipes_passed = coins_got = 0
level = 1
combo = 0
slow_t = invuln = banner = 0
magnet_t = bat_timer = 0
bats, warns = [], []          # warns: [y, frames_left]
shield = False
best = load_best()
particles, fx, popups = [], [], []
hill_off = ground_off = 0.0
shake = flash = 0
dead_vel = 0.0
frame = 0


def multiplier():
    return min(5, 1 + combo // 5)


def burst(x, y, color, n=14):
    for _ in range(n):
        ang = random.uniform(0, 2 * math.pi)
        sp = random.uniform(1.5, 4.5)
        fx.append([x, y, math.cos(ang) * sp, math.sin(ang) * sp, random.randint(18, 30), color])


def spawn_pipe(x):
    prev = pipes[-1] if pipes else None
    p = Pipe(x, level)
    pipes.append(p)

    # a coin (or a risky gem near the pipe edge) inside the gap
    if random.random() < GEM_CHANCE:
        off = random.choice((-1, 1)) * p.gap * 0.34
        items.append(Item(0, 0, "gem", p, off))
    else:
        if p.bar:
            off = random.choice((-1, 1)) * p.gap * 0.32     # keep clear of the bar
        else:
            off = random.uniform(-0.3, 0.3) * p.gap
        items.append(Item(0, 0, "coin", p, off))

    # a curved coin trail to follow between the previous pipe and this one
    if prev:
        x0, x1 = prev.x + PIPE_W + 30, p.x - 30
        y0, y1 = prev.base, p.base
        power = None
        if random.random() < POWERUP_CHANCE:
            power = random.choices(list(POWER_WEIGHTS), weights=list(POWER_WEIGHTS.values()))[0]
        n = 5
        for i in range(n):
            f = (i + 1) / (n + 1)
            s = f * f * (3 - 2 * f)
            cx, cy = x0 + (x1 - x0) * f, y0 + (y1 - y0) * s
            if power and i == n // 2:
                items.append(Item(cx, cy, power))
            else:
                items.append(Item(cx, cy, "coin"))


def spawn_rain(spd):
    """Coins that fall from the sky and drift in; they reach the bird at varied heights."""
    for _ in range(RAIN_COINS):
        x = W + random.uniform(30, 330)
        frames = (x - BIRD_X) / max(spd, 1.0)
        vy = random.uniform(1.2, 2.2)
        y_at_bird = random.uniform(60, PH - 70)
        items.append(Item(x, y_at_bird - vy * frames, "coin", vy=vy, rain=True))


def pick_bat_y():
    """Random bat height, kept clear of any pipe gap the bat will cross at the bird."""
    bvx = BAT_SPEED + 0.15 * (level - 1)
    frames = BAT_WARN + (W + 30 - BIRD_X) / bvx
    y = random.randint(70, PH - 70)
    for _ in range(12):
        y = random.randint(70, PH - 70)
        ok = True
        for p in pipes:
            px = p.x - eff * frames
            if abs(px + PIPE_W / 2 - BIRD_X) < PIPE_W / 2 + 70:
                if abs(y - p.base) < p.gap / 2 + p.amp + 45:
                    ok = False
        if ok:
            break
    return y


def hurt():
    """A hit: the shield absorbs it, otherwise the run ends. Returns True if the run ended."""
    global state, shake, flash, dead_vel, combo, shield, invuln, best
    if shield:
        shield, invuln, shake = False, INVULN_TIME, 8
        burst(BIRD_X, bird_y, (110, 180, 255), 22)
        play("pop")
        return False
    state, shake, flash, dead_vel = "dead", 14, 8, 0.0
    combo = 0
    play("crash")
    if points > best:
        best = points
        save_best(best)
    return True


def reset_run():
    global state, bird_y, move, pipes, items, points, pipes_passed, coins_got
    global level, combo, slow_t, invuln, banner, shield, particles, fx, popups, dead_vel
    global magnet_t, bat_timer, bats, warns
    state = "play"
    bird_y, move, dead_vel = PH / 2, 0.0, 0.0
    pipes, items = [], []
    points = pipes_passed = coins_got = 0
    level, combo = 1, 0
    slow_t = invuln = banner = magnet_t = 0
    bat_timer = random.randint(300, 500)
    bats, warns = [], []
    shield = False
    particles, fx, popups = [], [], []
    spawn_pipe(W + 60)


running = True
while running:
    t_ms = pygame.time.get_ticks()
    frame += 1

    d = read_distance()
    hand_lost = ser is not None and (t_ms - last_data > HAND_TIMEOUT)

    for e in pygame.event.get():
        if e.type == pygame.QUIT:
            running = False
        if e.type == pygame.KEYDOWN:
            if e.key == pygame.K_ESCAPE:
                running = False
            if e.key == pygame.K_SPACE and not hand_lost:
                if state == "start":
                    reset_run()
                elif state == "dead":
                    state = "start"
                    pipes, items, particles, fx, popups = [], [], [], [], []
                    bird_y, move, dead_vel = PH / 2, 0.0, 0.0
                    shield, slow_t, invuln, combo, magnet_t = False, 0, 0, 0, 0
                    bats, warns = [], []

    t = (min(max(d, NEAR), FAR) - NEAR) / (FAR - NEAR)     # 0 near .. 1 far
    target = (PH - 30) - t * (PH - 60)                      # far = high

    speed = min(MAX_SPEED, BASE_SPEED + SPEED_PER_LEVEL * (level - 1))
    slowf = SLOW_FACTOR if slow_t > 0 else 1.0
    eff = speed * slowf
    active = not (state == "play" and hand_lost)

    if active and state in ("start", "play"):
        move = max(-MAX_MOVE, min(MAX_MOVE, (target - bird_y) * SMOOTH))
        bird_y += move
        bird_y = max(R, min(PH - R, bird_y))

        hill_off = (hill_off + eff * 0.3) % W
        ground_off += eff
        for c in clouds:
            c[0] -= c[3]
            if c[0] < -150:
                c[0], c[1] = W + 20, random.randint(30, 260)

        if frame % 2 == 0:
            particles.append([BIRD_X - 14, bird_y + random.uniform(-4, 4),
                              random.randint(14, 24), random.uniform(2, 4)])

    if state == "play" and active:
        if slow_t > 0:
            slow_t -= 1
        if magnet_t > 0:
            magnet_t -= 1
        if invuln > 0:
            invuln -= 1
        if banner > 0:
            banner -= 1

        for p in pipes:
            p.x -= eff
            p.age += slowf
        if pipes[-1].x <= W - PIPE_SPACING:
            spawn_pipe(W + 10)
        if pipes[0].x < -PIPE_W - 10:
            pipes.pop(0)
        for it in items:
            it.update(eff, slowf)
        if magnet_t > 0:
            for it in items:
                if it.taken or it.kind not in ("coin", "gem"):
                    continue
                dx, dy = BIRD_X - it.x, bird_y - it.y
                dd = math.hypot(dx, dy)
                if 1 < dd < MAGNET_RANGE:
                    it.pipe, it.vy = None, 0.0
                    it.x += dx / dd * MAGNET_PULL
                    it.y += dy / dd * MAGNET_PULL

        # pipes: scoring and collision
        for p in pipes:
            if not p.passed and p.x + PIPE_W < BIRD_X - R:
                p.passed = True
                pipes_passed += 1
                points += 1
                new_level = pipes_passed // PIPES_PER_LEVEL + 1
                if new_level > level:
                    level, banner = new_level, 100
                    play("level")
            if invuln > 0:
                continue
            hit = False
            if BIRD_X + R > p.x and BIRD_X - R < p.x + PIPE_W:
                gy = p.gy()
                if bird_y - R < gy - p.gap / 2 or bird_y + R > gy + p.gap / 2:
                    hit = True
            if not hit and p.bar and abs(p.x + PIPE_W / 2 - BIRD_X) < PIPE_W / 2 + 60:
                a, b = bar_ends(p)
                if seg_dist(BIRD_X, bird_y, a, b) < R * 0.85 + BAR_THICK / 2:
                    hit = True
            if hit and hurt():
                break

        # bats: warning arrow, flight, collision
        if state == "play":
            if level >= BAT_FROM_LEVEL:
                bat_timer -= 1
                if bat_timer <= 0:
                    n = 2 if (level >= 5 and random.random() < 0.3) else 1
                    for _ in range(n):
                        warns.append([pick_bat_y(), BAT_WARN])
                    bat_timer = max(240, random.randint(BAT_MIN_FRAMES, BAT_MAX_FRAMES) - 25 * level)
            bvx = BAT_SPEED + 0.15 * (level - 1)
            for wn in warns:
                wn[1] -= 1
                if wn[1] <= 0:
                    bats.append(Bat(wn[0]))
            warns = [wn for wn in warns if wn[1] > 0]
            for b in bats:
                b.update(bvx, slowf)
                if (not b.dead and invuln <= 0
                        and math.hypot(b.x - BIRD_X, b.y - bird_y) < R * 0.85 + BAT_HIT_R):
                    b.dead = True
                    burst(b.x, b.y, (150, 90, 200), 14)
                    if hurt():
                        break
            bats = [b for b in bats if not b.dead and b.x > -50]

        # items: pickup and missed-coin combo reset
        if state == "play":
            rain_req = False
            for it in items:
                if it.taken:
                    continue
                reach = R + (COIN_R if it.kind in ("coin", "gem") else 16)
                if math.hypot(it.x - BIRD_X, it.y - bird_y) < reach:
                    it.taken = True
                    if it.kind in ("coin", "gem"):
                        combo += 1
                        val = 5 if it.kind == "gem" else 1
                        gain = val * multiplier()
                        points += gain
                        coins_got += 1
                        txt = f"+{gain}" + (f" x{multiplier()}" if multiplier() > 1 else "")
                        popups.append([it.x, it.y, 40, txt, (255, 235, 90)])
                        burst(it.x, it.y, (255, 220, 60) if it.kind == "coin" else (120, 230, 255), 8)
                        play("gem" if it.kind == "gem" else "coin")
                    elif it.kind == "shield":
                        shield = True
                        popups.append([it.x, it.y, 50, "SHIELD", (130, 190, 255)])
                        burst(it.x, it.y, (110, 180, 255), 14)
                        play("power")
                    elif it.kind == "slow":
                        slow_t = SLOW_TIME
                        popups.append([it.x, it.y, 50, "SLOW-MO", (200, 150, 255)])
                        burst(it.x, it.y, (170, 110, 240), 14)
                        play("power")
                    elif it.kind == "magnet":
                        magnet_t = MAGNET_TIME
                        popups.append([it.x, it.y, 50, "MAGNET", (255, 120, 110)])
                        burst(it.x, it.y, (230, 70, 70), 14)
                        play("power")
                    elif it.kind == "rain":
                        rain_req = True
                        popups.append([it.x, it.y, 60, "COIN RAIN!", (255, 235, 90)])
                        burst(it.x, it.y, (255, 220, 60), 18)
                        play("power")
                elif it.kind in ("coin", "gem") and not it.rain and it.x < BIRD_X - R - COIN_R:
                    it.taken = True          # missed: breaks the combo
                    if combo >= 3:
                        popups.append([BIRD_X + 40, bird_y - 30, 40, "combo lost", (255, 120, 100)])
                    combo = 0
            if rain_req:
                spawn_rain(eff)
            items = [it for it in items if it.x > -40]

    if state == "dead":
        dead_vel += 0.6
        bird_y = min(PH - R, bird_y + dead_vel)
        move = 8

    if active:
        for p in particles:
            p[0] -= eff
            p[2] -= 1
        particles = [p for p in particles if p[2] > 0]
    for f in fx:
        f[0] += f[2]
        f[1] += f[3]
        f[3] += 0.1
        f[4] -= 1
    fx = [f for f in fx if f[4] > 0]
    for pu in popups:
        pu[1] -= 0.8
        pu[2] -= 1
    popups = [pu for pu in popups if pu[2] > 0]

    # ---------------- Draw ----------------
    canvas.blit(SKY, (0, 0))
    for c in clouds:
        draw_cloud(canvas, c[0], c[1], c[2])
    canvas.blit(HILLS_FAR, (-hill_off * 0.5, 0))
    canvas.blit(HILLS_FAR, (W - hill_off * 0.5, 0))
    canvas.blit(HILLS_NEAR, (-hill_off, 0))
    canvas.blit(HILLS_NEAR, (W - hill_off, 0))

    draw_pipes(canvas, pipes)
    for it in items:
        if not it.taken:
            draw_item(canvas, it, t_ms)
    draw_ground(canvas, ground_off)
    for b in bats:
        draw_bat(canvas, b, t_ms)

    for x, y, life, r in particles:
        s = pygame.Surface((int(r * 2), int(r * 2)), pygame.SRCALPHA)
        pygame.draw.circle(s, (255, 255, 255, int(160 * life / 24)), (int(r), int(r)), int(r))
        canvas.blit(s, (x - r, y - r))

    sh = pygame.Surface((40, 10), pygame.SRCALPHA)
    pygame.draw.ellipse(sh, (0, 0, 0, 50), (0, 0, 40, 10))
    canvas.blit(sh, (BIRD_X - 20, PH - 6))

    blink_hidden = invuln > 0 and (invuln // 4) % 2 == 0
    if not blink_hidden:
        draw_bird(canvas, bird_y, move, t_ms)
    if shield:
        bub = pygame.Surface((90, 90), pygame.SRCALPHA)
        pulse = 4 + int(math.sin(t_ms * 0.008) * 2)
        pygame.draw.circle(bub, (110, 180, 255, 70), (45, 45), R + 10 + pulse)
        pygame.draw.circle(bub, (190, 225, 255, 200), (45, 45), R + 10 + pulse, 3)
        canvas.blit(bub, (BIRD_X - 45, int(bird_y) - 45))

    if magnet_t > 0:
        mr = MAGNET_RANGE
        ring = pygame.Surface((2 * mr, 2 * mr), pygame.SRCALPHA)
        pygame.draw.circle(ring, (255, 90, 90, 26), (mr, mr), mr)
        pygame.draw.circle(ring, (255, 130, 130, 110), (mr, mr), mr, 2)
        canvas.blit(ring, (BIRD_X - mr, int(bird_y) - mr))

    for f in fx:
        pygame.draw.circle(canvas, f[5], (int(f[0]), int(f[1])), 3)
    for x, y, life, txt, col in popups:
        draw_text(canvas, txt, font_small, col, (int(x), int(y)))

    if slow_t > 0:
        tint = pygame.Surface((W, H), pygame.SRCALPHA)
        tint.fill((110, 90, 255, 38))
        canvas.blit(tint, (0, 0))

    # HUD
    if state == "play":
        draw_text(canvas, str(points), font_big, (255, 255, 255), (W // 2, 60))
        draw_text(canvas, f"LEVEL {level}", font_small, (255, 255, 255), (W // 2, 105))
        if combo >= 2:
            draw_text(canvas, f"COMBO {combo}  x{multiplier()}", font_small, (255, 235, 90), (W // 2, 130))
        yy = 24
        if shield:
            draw_text(canvas, "SHIELD", font_small, (130, 190, 255), (50, yy))
            yy += 26
        if slow_t > 0:
            draw_text(canvas, "SLOW-MO", font_small, (200, 150, 255), (54, yy))
            pygame.draw.rect(canvas, (30, 30, 50), (12, yy + 14, 84, 8), border_radius=4)
            pygame.draw.rect(canvas, (200, 150, 255), (12, yy + 14, int(84 * slow_t / SLOW_TIME), 8),
                             border_radius=4)
            yy += 36
        if magnet_t > 0:
            draw_text(canvas, "MAGNET", font_small, (255, 130, 120), (50, yy))
            pygame.draw.rect(canvas, (30, 30, 50), (12, yy + 14, 84, 8), border_radius=4)
            pygame.draw.rect(canvas, (255, 130, 120), (12, yy + 14, int(84 * magnet_t / MAGNET_TIME), 8),
                             border_radius=4)
        for wn_y, wn_f in warns:
            if wn_f > 20 or (wn_f // 3) % 2 == 0:
                pygame.draw.polygon(canvas, (255, 70, 60),
                                    [(W - 82, int(wn_y)), (W - 52, int(wn_y) - 16), (W - 52, int(wn_y) + 16)])
                draw_text(canvas, "!", font_small, (255, 255, 255), (W - 42, int(wn_y)))
        if banner > 0:
            draw_text(canvas, f"LEVEL {level}", font_big, (255, 230, 80), (W // 2, 220))
            note = {BAT_FROM_LEVEL: "Watch out for bats!",
                    MOVING_FROM_LEVEL: "Pipes are moving!",
                    BAR_FROM_LEVEL: "Spinning bars ahead!"}.get(level)
            if note:
                draw_text(canvas, note, font_small, (255, 255, 255), (W // 2, 262))
    elif state == "start":
        draw_text(canvas, "HAND FLAPPY", font_big, (255, 230, 80), (W // 2, 140))
        draw_text(canvas, "Move your hand to fly", font_mid, (255, 255, 255), (W // 2, 215))
        draw_text(canvas, "Grab coins, shields, magnets and coin rain", font_small, (255, 255, 255), (W // 2, 262))
        draw_text(canvas, "Chain coins for a combo multiplier", font_small, (255, 235, 90), (W // 2, 288))
        draw_text(canvas, f"Best {best}", font_small, (255, 255, 255), (W // 2, 325))
        if not hand_lost:
            draw_text(canvas, "Press SPACE to start", font_small, (255, 255, 255), (W // 2, 360))
    elif state == "dead":
        panel = pygame.Surface((300, 230), pygame.SRCALPHA)
        pygame.draw.rect(panel, (20, 30, 50, 190), (0, 0, 300, 230), border_radius=18)
        pygame.draw.rect(panel, (255, 255, 255, 220), (0, 0, 300, 230), 3, border_radius=18)
        canvas.blit(panel, (W // 2 - 150, 170))
        draw_text(canvas, "GAME OVER", font_mid, (255, 100, 80), (W // 2, 205))
        draw_text(canvas, f"Score  {points}", font_mid, (255, 255, 255), (W // 2, 255))
        draw_text(canvas, f"Best   {best}", font_mid, (255, 230, 80), (W // 2, 300))
        draw_text(canvas, f"Level {level}   Coins {coins_got}", font_small, (255, 255, 255), (W // 2, 340))
        draw_text(canvas, "Press SPACE", font_small, (255, 255, 255), (W // 2, 372))
    draw_hud_meter(canvas, d)

    if hand_lost:
        dim = pygame.Surface((W, H), pygame.SRCALPHA)
        dim.fill((0, 0, 0, 110))
        canvas.blit(dim, (0, 0))
        draw_text(canvas, "Show your hand", font_mid, (255, 255, 255), (W // 2, H // 2 - 10))
        if state == "play":
            draw_text(canvas, "(paused)", font_small, (255, 255, 255), (W // 2, H // 2 + 28))

    if flash > 0:
        fl = pygame.Surface((W, H), pygame.SRCALPHA)
        fl.fill((255, 255, 255, int(200 * flash / 8)))
        canvas.blit(fl, (0, 0))
        flash -= 1

    sx = sy = 0
    if shake > 0:
        sx, sy = random.randint(-shake, shake) // 2, random.randint(-shake, shake) // 2
        shake -= 1
    screen.fill((0, 0, 0))
    screen.blit(canvas, (sx, sy))
    pygame.display.flip()
    clock.tick(FPS)

if ser:
    ser.close()
pygame.quit()
sys.exit()
