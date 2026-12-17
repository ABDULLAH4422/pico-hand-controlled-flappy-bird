# Hand-controlled Flappy Bird (Raspberry Pi Pico + HC-SR04)
# pip install pygame pyserial
import math
import random
import sys

import pygame
import serial
from collections import deque

# ---------------- Settings ----------------
PORT = "COM9"            # your Pico port
BAUD = 115200
NEAR, FAR = 6, 23        # hand range in cm (smaller range = more sensitive)
SMOOTH = 0.42            # how quickly the bird follows (higher = quicker)
MAX_MOVE = 8            # max pixels per frame
FILTER_N = 20             # median filter size (kills sudden spikes)
DIST_EMA = 0.3           # smoothing of the distance (lower = smoother)

W, H = 800, 640
GROUND_H = 80
PH = H - GROUND_H        # height of the play area
FPS = 60
BIRD_X, R = 120, 16
GAP, PIPE_W, SPEED = 170, 70, 3
PIPE_SPACING = 250

# ---------------- Setup ----------------
pygame.init()
pygame.display.set_caption("Hand Flappy Bird")
screen = pygame.display.set_mode((W, H))
canvas = pygame.Surface((W, H))
clock = pygame.time.Clock()

font_big = pygame.font.SysFont("arial", 56, bold=True)
font_mid = pygame.font.SysFont("arial", 32, bold=True)
font_small = pygame.font.SysFont("arial", 18, bold=True)

# Serial (falls back to mouse control if the Pico is not available)
ser = None
try:
    ser = serial.Serial(PORT, BAUD, timeout=0)
    print("Connected to", PORT)
except Exception as e:
    print("Could not open", PORT, "->", e)
    print("Using MOUSE control instead (move the mouse up/down).")

buf, dist = "", (NEAR + FAR) / 2
window = deque(maxlen=FILTER_N)


def read_distance():
    global buf, dist
    if ser is None:
        mx, my = pygame.mouse.get_pos()
        t = 1 - min(max(my, 0), PH) / PH
        dist = NEAR + t * (FAR - NEAR)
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
        if not (2 <= v <= 150):          # ignore impossible readings
            continue
        window.append(v)
        med = sorted(window)[len(window) // 2]   # median removes spikes
        dist += (med - dist) * DIST_EMA          # then smooth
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
        # body
        pygame.draw.ellipse(s, (250, 205, 40), (4, 6, 36, 30))
        pygame.draw.ellipse(s, (190, 115, 20), (4, 6, 36, 30), 2)
        # belly
        pygame.draw.ellipse(s, (255, 238, 160), (11, 22, 24, 12))
        # tail
        pygame.draw.polygon(s, (230, 150, 30), [(6, 18), (0, 14), (0, 24)])
        # wing
        wy = 16 + (wing - 1) * 6
        pygame.draw.ellipse(s, (240, 165, 30), (8, wy, 18, 11))
        pygame.draw.ellipse(s, (190, 115, 20), (8, wy, 18, 11), 2)
        # eye
        pygame.draw.circle(s, (255, 255, 255), (32, 16), 6)
        pygame.draw.circle(s, (0, 0, 0), (34, 16), 3)
        pygame.draw.circle(s, (255, 255, 255), (35, 15), 1)
        # beak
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


def draw_pipes(surf, pipes):
    for x, gy, _ in pipes:
        top_end = int(gy - GAP / 2)
        bot_start = int(gy + GAP / 2)
        surf.blit(PIPE_BODY, (x, top_end - PH))
        surf.blit(PIPE_BODY, (x, bot_start))
        surf.blit(PIPE_CAP, (x - 6, top_end - 30))
        surf.blit(PIPE_CAP, (x - 6, bot_start))


def draw_bird(surf, y, move, t_ms):
    frame = BIRD[(t_ms // 90) % 3] if move < 1 else BIRD[(t_ms // 60) % 3]
    angle = max(-60, min(30, -move * 4))
    img = pygame.transform.rotozoom(frame, angle, 1)
    surf.blit(img, img.get_rect(center=(BIRD_X, int(y))))


def draw_hud_meter(surf, d):
    """Small bar showing where your hand is within the range."""
    t = (min(max(d, NEAR), FAR) - NEAR) / (FAR - NEAR)
    x, y0, h = W - 28, 120, 200
    pygame.draw.rect(surf, (0, 0, 0, 90), (x, y0, 12, h), border_radius=6)
    pygame.draw.rect(surf, (255, 255, 255), (x, y0, 12, h), 2, border_radius=6)
    ky = y0 + h - int(t * h)
    pygame.draw.circle(surf, (255, 90, 60), (x + 6, ky), 9)
    pygame.draw.circle(surf, (255, 255, 255), (x + 6, ky), 9, 2)
    label = font_small.render(f"{d:4.1f} cm", True, (255, 255, 255))
    surf.blit(label, (W - label.get_width() - 10, y0 + h + 8))


# ---------------- Game state ----------------
def new_pipe(x):
    return [x, random.randint(150, PH - 150), False]


state = "start"           # start, play, dead
bird_y, move = PH / 2, 0.0
pipes = []
score, best = 0, 0
particles = []
hill_off = ground_off = 0.0
shake = 0
flash = 0
dead_vel = 0.0

running = True
while running:
    t_ms = pygame.time.get_ticks()
    for e in pygame.event.get():
        if e.type == pygame.QUIT:
            running = False
        if e.type == pygame.KEYDOWN:
            if e.key == pygame.K_ESCAPE:
                running = False
            if e.key == pygame.K_SPACE:
                if state == "start":
                    state, pipes, score = "play", [new_pipe(W + 60)], 0
                elif state == "dead":
                    state, pipes, score = "start", [], 0
                    bird_y, move, dead_vel = PH / 2, 0.0, 0.0

    d = read_distance()
    t = (min(max(d, NEAR), FAR) - NEAR) / (FAR - NEAR)     # 0 near .. 1 far
    target = (PH - 30) - t * (PH - 60)                      # far = high

    if state in ("start", "play"):
        err = target - bird_y
        if abs(err) < 3:                 # small dead zone stops tiny jitter
            err = 0
        move = max(-MAX_MOVE, min(MAX_MOVE, err * SMOOTH))
        bird_y += move
        bird_y = max(R, min(PH - R, bird_y))

        # scrolling
        hill_off = (hill_off + SPEED * 0.3) % W
        ground_off += SPEED
        for c in clouds:
            c[0] -= c[3]
            if c[0] < -150:
                c[0], c[1] = W + 20, random.randint(30, 260)

        # trail particles
        if t_ms % 3 == 0:
            particles.append([BIRD_X - 14, bird_y + random.uniform(-4, 4),
                              random.randint(14, 24), random.uniform(2, 4)])

    if state == "play":
        for p in pipes:
            p[0] -= SPEED
        if pipes[-1][0] < W - PIPE_SPACING:
            pipes.append(new_pipe(W + 10))
        if pipes[0][0] < -PIPE_W - 10:
            pipes.pop(0)
        for p in pipes:
            if not p[2] and p[0] + PIPE_W < BIRD_X - R:
                p[2] = True
                score += 1
            if BIRD_X + R > p[0] and BIRD_X - R < p[0] + PIPE_W:
                if bird_y - R < p[1] - GAP / 2 or bird_y + R > p[1] + GAP / 2:
                    state, shake, flash, dead_vel = "dead", 14, 8, 0.0
                    best = max(best, score)
                    break

    if state == "dead":
        dead_vel += 0.6
        bird_y = min(PH - R, bird_y + dead_vel)
        move = 8

    for p in particles:
        p[0] -= SPEED
        p[2] -= 1
    particles = [p for p in particles if p[2] > 0]

    # ---------------- Draw ----------------
    canvas.blit(SKY, (0, 0))
    for c in clouds:
        draw_cloud(canvas, c[0], c[1], c[2])
    canvas.blit(HILLS_FAR, (-hill_off * 0.5, 0))
    canvas.blit(HILLS_FAR, (W - hill_off * 0.5, 0))
    canvas.blit(HILLS_NEAR, (-hill_off, 0))
    canvas.blit(HILLS_NEAR, (W - hill_off, 0))

    draw_pipes(canvas, pipes)
    draw_ground(canvas, ground_off)

    for x, y, life, r in particles:
        s = pygame.Surface((int(r * 2), int(r * 2)), pygame.SRCALPHA)
        pygame.draw.circle(s, (255, 255, 255, int(160 * life / 24)), (int(r), int(r)), int(r))
        canvas.blit(s, (x - r, y - r))

    # shadow + bird
    sh = pygame.Surface((40, 10), pygame.SRCALPHA)
    pygame.draw.ellipse(sh, (0, 0, 0, 50), (0, 0, 40, 10))
    canvas.blit(sh, (BIRD_X - 20, PH - 6))
    draw_bird(canvas, bird_y, move, t_ms)

    # HUD
    if state == "play":
        draw_text(canvas, str(score), font_big, (255, 255, 255), (W // 2, 70))
    elif state == "start":
        draw_text(canvas, "HAND FLAPPY", font_big, (255, 230, 80), (W // 2, 150))
        draw_text(canvas, "Move your hand to fly", font_mid, (255, 255, 255), (W // 2, 230))
        draw_text(canvas, "Press SPACE to start", font_small, (255, 255, 255), (W // 2, 275))
    elif state == "dead":
        panel = pygame.Surface((300, 190), pygame.SRCALPHA)
        pygame.draw.rect(panel, (20, 30, 50, 190), (0, 0, 300, 190), border_radius=18)
        pygame.draw.rect(panel, (255, 255, 255, 220), (0, 0, 300, 190), 3, border_radius=18)
        canvas.blit(panel, (W // 2 - 150, 170))
        draw_text(canvas, "GAME OVER", font_mid, (255, 100, 80), (W // 2, 205))
        draw_text(canvas, f"Score  {score}", font_mid, (255, 255, 255), (W // 2, 255))
        draw_text(canvas, f"Best   {best}", font_mid, (255, 230, 80), (W // 2, 300))
        draw_text(canvas, "Press SPACE", font_small, (255, 255, 255), (W // 2, 340))
    draw_hud_meter(canvas, d)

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
