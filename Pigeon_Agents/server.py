"""Pigeon Agents server.  pip install aiohttp  |  python server.py [min_ready_players]"""
import asyncio, json, math, mimetypes, random, struct, sys
import socket as sk
from pathlib import Path
from aiohttp import web, WSMsgType

DT, ROUND, TAU = 1 / 30, 180, math.tau
BIRD_H, CROUCH_H, STEP_UP = .55, .40, .34
MIN = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 2
IDLE, WALK, RUN, PECK, COO, DEAD, LOAF, PREEN = range(8)
def _gun(body, head, gap, mag, res, rel, spread, scare, recoil, tier, cool=3.5, **extra):
    return dict(body=body, head=head, gap=gap, mag=mag, res=res, rel=rel, spread=spread, scare=scare, recoil=recoil, tier=tier, cool=cool, **extra)

GUNS = {
    1: _gun(45, 70, .45, 6, 12, 1.8, .004, 18, 1.6, 'starter', name='Revolver'),
    2: _gun(18, 27, .10, 24, 48, 1.5, .030, 18, .45, 'standard', name='SMG', auto=True),
    3: _gun(150, 150, 2.0, 1, 2, 2.2, 0, 24, 6.8, 'heavy', name='Bazooka', kind='rocket'),
    4: _gun(28, 50, .38, 8, 24, 1.3, .006, 5.0, .6, 'tactical', 2.0, name='Silenced', muted=True),
    5: _gun(15, 22, .90, 4, 12, 2.0, .075, 20, 2.8, 'standard', name='Shotgun', pellets=6, drop=(10, 22)),
    6: _gun(22, 34, .55, 18, 36, 1.6, .009, 18, .7, 'standard', name='Burst', burst=3, burst_gap=.07, ads_mult=.32),
    7: _gun(95, 140, 1.60, 3, 6, 2.3, .001, 26, 2.2, 'heavy', name='Sniper', fov=28),
    8: _gun(85, 85, 1.20, 2, 0, 0, 0, 22, .8, 'tactical', 2.0, name='Bread-Bomb', kind='bomb'),
    9: _gun(55, 55, .65, 1, 0, 0, 0, 6.0, 0, 'standard', 1.5, name='Pan', kind='melee', reach=1.55),
}
TIER = {4: 0, 8: 0, 2: 1, 5: 1, 6: 1, 9: 1, 3: 2, 7: 2}
BONUS = {1: 6, 2: 6, 3: 1, 4: 6, 5: 4, 6: 6, 7: 2}
MODES = ('all', 'stealth', 'chaos')

def box(cx, cz, hw, hd, y0, y1, kind): return [cx, cz, hw, hd, y0, y1, kind]
def span(x0, x1, z0, z1, y0, y1, kind): return box((x0 + x1) / 2, (z0 + z1) / 2, (x1 - x0) / 2, (z1 - z0) / 2, y0, y1, kind)
QUAD = [(sx, sz) for sx in (-1, 1) for sz in (-1, 1)]

def park():
    b = [box(0, 0, 3, 3, 0, .5, 'fountain'), box(0, 0, .5, .5, 0, 2.2, 'pedestal')]
    b += [box(x, z, 1.1, .3, 0, .5, 'bench') for x in (-9, 9) for z in (-12, 0, 12)]
    b += [box(x, z, 1.5, 1.5, 0, 2.5, 'pillar') for x, z in ((-20, -20), (20, 18), (-18, 19), (19, -17))]
    b += [box(x, z, 3, .6, 0, 1.1, 'hedge') for x, z in ((0, -18), (0, 18), (-23, 2), (23, -2))]
    return dict(half=30, npcs=40, boxes=b, updrafts=[], spawn_zones=[[-28, 28, -28, 28, 0]],
                crumbs=[(x, z + 1) for x in (-9, 9) for z in (-12, 0, 12)],
                crates=[(-15, 0, -8), (15, 0, 9), (-6, 0, 23), (7, 0, -24)])

def station():
    b = [span(-30, -5.5, -30, 30, 0, .9, 'platform'), span(5.5, 30, -30, 30, 0, .9, 'platform')]
    for side in (-1, 1):  # stairs from the tracks, two treads each
        for z in (-22, 22): b += [box(side * 5.2, z, .3, 1.5, 0, .6, 'stair'), box(side * 4.6, z, .3, 1.5, 0, .3, 'stair')]
    # parked train car: floor, roof, three doorways a side with gangways from the platforms
    b += [span(-2, 2, -14, 14, 0, .9, 'train_floor'), span(-2, 2, -14, 14, 3.1, 3.35, 'train_roof')]
    for x in (-1.92, 1.92):
        b += [span(x - .08, x + .08, z0, z1, .9, 3.1, 'train_wall') for z0, z1 in ((-14, -8.8), (-7.2, -.8), (.8, 7.2), (8.8, 14))]
    b += [box(0, z, 2, .1, .9, 3.1, 'train_wall') for z in (-14, 14)]
    b += [box(side * 3.75, z, 1.75, .6, .75, .9, 'gangway') for side in (-1, 1) for z in (-8, 8)]
    # footbridge, rails (open where the stairs arrive) and two stairways
    b += [span(-10.2, 10.2, -2.5, 2.5, 3.7, 4.0, 'bridge'), span(-10.2, 8.2, 2.42, 2.58, 4.0, 4.6, 'rail'),
          span(-8.2, 10.2, -2.58, -2.42, 4.0, 4.6, 'rail')]
    b += [box(x, 0, .08, 2.5, 4.0, 4.6, 'rail') for x in (-10.2, 10.2)]
    for side in (-1, 1):
        b += [box(side * 9.4, side * (2.8 + i * .6), .8, .3, .9, 4.0 - i * 3.1 / 11, 'stair') for i in range(11)]
    b += [box(x, z, .4, .4, .9, 4.3, 'pillar') for x in (-14, 14) for z in (-18, -9, 9, 18)]
    b += [box(x, z, 3, 8, 4.3, 4.45, 'canopy') for x in (-14, 14) for z in (-14, 14)]
    b += [box(22, -8, 1.2, 1.2, .9, 3.2, 'ticket_booth'), box(-22, 8, 1.2, 1.2, .9, 3.2, 'ticket_booth')]
    b += [box(x, z, .5, .4, .9, 2.7, 'vending') for x in (-27, 27) for z in (-4, 4)]
    b += [box(x, z, 1.1, .3, .9, 1.4, 'bench') for x in (-18, 18) for z in (-4, 4)]
    return dict(half=30, npcs=40, boxes=b, updrafts=[], spawn_zones=[[-28, -7, -28, 28, .9], [7, 28, -28, 28, .9]],
                crumbs=[(x, z) for x in (-24, -12, 12, 24) for z in (-14, 14)],
                crates=[(23.8, .9, -8), (-23.8, .9, 8), (0, .9, 4), (0, 4.0, 0), (26, .9, 20)])

def rooftops():
    b = []
    for sx, sz in QUAD:  # four buildings, parapets on the outer rim only
        b += [box(sx * 14.25, sz * 14.25, 11.75, 11.75, 0, 4.0, 'roof'),
              box(sx * 25.9, sz * 14.25, .1, 11.75, 4.0, 4.55, 'parapet'), box(sx * 14.25, sz * 25.9, 11.75, .1, 4.0, 4.55, 'parapet'),
              box(sx * 8, sz * 8, 1, .7, 4.0, 5.0, 'ac'), box(sx * 14, sz * 10, 1.2, .8, 4.0, 4.65, 'skylight'),
              box(sx * 22, sz * 8, .35, .35, 4.0, 4.9, 'vent')]
    b += [box(x, z, 1, .7, 4.0, 5.0, 'ac') for x, z in ((-19, -18), (-19, 18), (19, 18), (20, -9))]
    b += [box(0, z, 2.6, .5, 3.85, 4.05, 'plank') for z in (-14, 14)]
    b += [box(x, 0, 1.1, 2.6, 3.75, 4.0, 'duct') for x in (-14, 14)]
    b += [box(20, -20, 2, 2, 5.9, 6.2, 'water_tower')]
    b += [box(17.7 - i * .6, -20, .3, .8, 4.0, 6.2 - i * .275, 'stair') for i in range(8)]
    vents = [(0, -22), (0, -6), (0, 6), (0, 22), (-21, 0), (21, 0)]
    return dict(half=28, npcs=36, boxes=b, updrafts=[[x, z, 1.3, 0, 5.8] for x, z in vents],
                spawn_zones=[[*sorted((sx * 3.5, sx * 25)), *sorted((sz * 3.5, sz * 25)), 4.0] for sx, sz in QUAD],
                crumbs=[(sx * 11, sz * 18) for sx, sz in QUAD],
                crates=[(-22, 4.0, -22), (8, 4.0, -23), (-22, 4.0, 22), (22, 4.0, 22), (20, 6.2, -20, 'heavy')])

def bazaar():
    b = [span(x - .35, x + .35, z0, z1, 0, 3.6, 'alley_wall') for x in (-13, 13) for z0, z1 in ((-28, -18), (-14, -2), (2, 14), (18, 28))]
    for x in (-5.5, 5.5):
        for z in (-20, -10, 10, 20): b += [box(x, z, .5, 1.4, 0, .95, 'stall'), box(x, z, 1.2, 1.8, 2.45, 2.65, 'awning')]
    b += [box(x, z, .55, .55, 0, h, 'crate_stack') for x, z, h in (
        (-2, -5, .7), (3, 5, .7), (18, 9, .7), (-18, -9, 1.4), (-18, -7.6, .7), (18, -12, 1.4), (-18, 12, .7),
        (3.6, -13.4, .7), (3.6, -12, 1.4), (4.2, -10.6, 2.0), (-3.6, 13.4, .7), (-3.6, 12, 1.4), (-4.2, 10.6, 2.0))]
    b += [box(0, 24, 1.8, .5, 0, .95, 'stall')]
    b += [box(x, z, .08, .08, 0, 2.4, 'umbrella') for x in (-3, 3) for z in (-16, 16)]
    return dict(half=28, npcs=40, boxes=b, updrafts=[],
                spawn_zones=[[-4, 4, -27, 27, 0], [-25, -15, -26, 26, 0], [15, 25, -26, 26, 0]],
                crumbs=[(x, z) for x in (-4, 4) for z in (-20, -10, 10, 20)] + [(0, 22.8)],
                crates=[(18, 0, -22), (-18, 0, 22), (0, 0, 26), (-18, 0, -18), (20, 0, 4)])

MAPS = {'park': park(), 'station': station(), 'rooftops': rooftops(), 'bazaar': bazaar()}
ROOMS = {}

def inside(x, z, b): return abs(x - b[0]) < b[2] + .2 and abs(z - b[1]) < b[3] + .2
def blocked(x, z, y, half, boxes, crouch=False):
    top = y + (CROUCH_H if crouch else BIRD_H)
    return abs(x) > half or abs(z) > half or any(inside(x, z, b) and y < b[5] - STEP_UP and top > b[4] + .02 for b in boxes)
def ground(x, z, y, boxes): return max((b[5] for b in boxes if inside(x, z, b) and y >= b[5] - STEP_UP), default=0)
def ceiling(x, z, old, new, boxes, crouch=False):
    """Highest y the bird may reach this tick if its head meets something overhead, else None."""
    h = CROUCH_H if crouch else BIRD_H
    low = [b[4] for b in boxes if inside(x, z, b) and old + h - .05 <= b[4] < new + h]
    return min(low) - h if low else None
def turn(a, b, s):
    d = (b - a + math.pi) % TAU - math.pi
    return (a + max(-s, min(s, d)) + math.pi) % TAU - math.pi

def free_spot(M):
    zones = M['spawn_zones']
    while True:
        x0, x1, z0, z1, low = random.choices(zones, [(z[1] - z[0]) * (z[3] - z[2]) for z in zones])[0]
        x, z = random.uniform(x0, x1), random.uniform(z0, z1)
        y = ground(x, z, low, M['boxes'])
        if abs(y - low) < .05 and not blocked(x, z, y, M['half'], M['boxes']): return x, y, z

def step(b, dx, dz, M):
    if not blocked(b.x + dx, b.z, b.y, M['half'], M['boxes'], b.crouch): b.x += dx
    if not blocked(b.x, b.z + dz, b.y, M['half'], M['boxes'], b.crouch): b.z += dz

def fall(b, M, gravity):
    """Vertical motion, including heads bumping overhangs."""
    g = ground(b.x, b.z, b.y, M['boxes'])
    b.vy -= gravity * DT
    y = b.y + b.vy * DT
    if b.vy > 0:
        cap = ceiling(b.x, b.z, b.y, y, M['boxes'], b.crouch)
        if cap is not None: y, b.vy = max(b.y, cap), 0
    b.y = y
    if b.y <= g: b.y, b.vy = g, 0

def updraft(b, M):
    for x, z, r, base, vy in M['updrafts']:
        if base - .1 <= b.y < 4.2 and math.hypot(b.x - x, b.z - z) < r: b.vy = max(b.vy, vy if b.p else vy * .78)  # NPCs fall more lightly

def ray_box(o, d, b):
    t0, t1 = 0., 80.
    for a, lo, hi in ((0, b[0] - b[2], b[0] + b[2]), (1, b[4], b[5]), (2, b[1] - b[3], b[1] + b[3])):
        if abs(d[a]) < 1e-9:
            if not lo <= o[a] <= hi: return 80.
            continue
        u, v = (lo - o[a]) / d[a], (hi - o[a]) / d[a]
        t0, t1 = max(t0, min(u, v)), min(t1, max(u, v))
    return t0 if t0 <= t1 else 80.

SURFACE = {'bench': 'bench', 'plank': 'bench', 'stall': 'bench', 'crate_stack': 'bench', 'pillar': 'brick',
           'alley_wall': 'brick', 'hedge': 'hedge', 'awning': 'hedge'}

def surface_at(q, name):
    """What a bullet ending at q struck; '' means open air."""
    x, y, z = q
    for cx, cz, w, dp, y0, y1, kind in MAPS[name]['boxes']:
        if abs(x - cx) <= w + .01 and abs(z - cz) <= dp + .01 and y0 - .01 <= y <= y1 + .01:
            if kind == 'fountain': return 'water' if y > y1 - .02 and abs(x) < 2.5 and abs(z) < 2.5 else 'fountain'
            return SURFACE.get(kind, 'stone')
    if y <= .01: return 'grass' if name == 'park' and abs(x) >= 4 and abs(z) >= 4 else 'paver'
    return ''

def cover_at(b, x, z, fx, fz, boxes):
    """Closest box shortly ahead of (x, z) that is tall enough to hide behind."""
    for d in (.35, .65, .90):
        for c in boxes:
            if c[5] - b.y > .35 and c[4] < b.y + BIRD_H and inside(x + fx * d, z + fz * d, c): return c

def peek_target(b, p, k, sprint, M):
    """World-space (x, y, z) lean wanted this tick."""
    boxes = M['boxes']
    fx, fz = math.sin(p.yaw), math.cos(p.yaw)
    rx, rz = -fz, fx
    c = cover_at(b, b.x, b.z, fx, fz, boxes)
    rise = c[5] - b.y if c else 0
    side = (1 if k & 2048 else 0) - (1 if k & 1024 else 0)  # manual peek, armed or not
    auto = bool(p.gun and (k & 192 or p.want or p.burst)) and not sprint and c is not None
    tx = ty = tz = 0.
    def free(x, z): return not blocked(x, z, b.y, M['half'], boxes, b.crouch)
    def lean(amount, sign):
        lx, lz = rx * sign * amount, rz * sign * amount
        return (lx, lz) if free(b.x + lx, b.z + lz) else None
    if auto and rise <= 1.0 and (b.crouch or BIRD_H < rise + .08):
        ty = min(.42 if rise <= .65 else .62, rise + .14)
        if free(b.x + fx * .08, b.z + fz * .08): tx, tz = fx * .08, fz * .08
    if side and not sprint:
        v = lean(.48 if rise > .65 else .32, side)
        if v: tx, tz = v
    elif auto and rise > 1.0:
        for sign, amount in ((p.sw, .50), (p.sw, .58), (-p.sw, .50), (-p.sw, .58)):
            v = lean(amount, sign)
            if v and not cover_at(b, b.x + v[0], b.z + v[1], fx, fz, boxes): break
        else: v = lean(.28, p.sw)
        if v: tx, tz = v
    return tx, ty, tz

def ray_ball(o, d, c, r):
    v = [c[i] - o[i] for i in range(3)]
    p = sum(v[i] * d[i] for i in range(3))
    q = sum(i * i for i in v) - p * p
    if not (p > 0 and q < r * r): return 80.
    t = p - math.sqrt(r * r - q)
    return t if t > 0 else 80.

class Bird:
    def __init__(s, x, y, z, p=None):
        s.x, s.z, s.tx, s.tz, s.y, s.vy = x, z, x, z, y, 0.
        s.yaw, s.t = random.uniform(-3, 3), random.random() * 2
        s.p, s.anim, s.alive, s.panic, s.hp = p, IDLE, True, False, 100
        s.vx = s.vz = 0.
        s.crouch = s.brake = False
        s.px = s.py = s.pz = 0.
        s.coat, s.flee, s.zig, s.side = 0, 0., 0., 1
        s.riding = False

class Player:
    def __init__(s, name):
        s.name, s.ready, s.bird, s.q = name, False, None, asyncio.Queue()
        s.reset()
    def reset(s):
        s.sw = 1
        s.loaf = s.preen = 0.
        s.keys = s.rt = s.gun = s.sec = s.reload_gun = s.kills = s.oops = 0
        s.yaw = s.pitch = s.ready_at = s.next = s.cool = s.reload = s.peck = s.coo = s.stun = s.holster = 0.
        s.ammo, s.want = {1: [6, 12]}, False
        s.burst, s.burst_at = 0, 0.
        s.smoked, s.smoked_gun = 0., 0
    def send(s, m):
        # slow link: skip position frames first, keep round messages
        if s.q.qsize() < (15 if isinstance(m, bytes) else 500): s.q.put_nowait(m)

class Room:
    def __init__(s):
        s.players, s.birds, s.rockets, s.crates, s.hist = set(), [], [], [], {}
        s.phase, s.now, s.until, s.tick, s.task, s.solo = 'lobby', 0., 0., 0, None, False
        s.min, s.auto, s.sec_left = MIN, 0, None
        s.host, s.map_choice, s.wmode, s.map, s.lan, s.ids = None, 'park', 'all', 'park', '', 0

    def cast(s, **m):
        m = json.dumps(m)
        for p in s.players: p.send(m)

    @property
    def M(s): return MAPS[s.map]

    def join(s, p):
        s.players.add(p)
        if not s.host: s.host = p

    def leave(s, p):
        s.players.discard(p)
        if p.bird: p.bird.alive = False
        if s.host is p: s.host = next(iter(s.players), None)
        if s.players: s.lobby()

    def lobby(s):
        for p in s.players:
            p.send(json.dumps(dict(t='phase', phase=s.phase, need=s.min, wait=s.sec_left, host=s.host.name if s.host else '',
                                   youHost=p is s.host, map=s.map_choice, wmode=s.wmode, players=[[q.name, q.ready] for q in s.players])))

    def map_message(s):
        M = s.M
        return dict(t='map', id=s.map, boxes=M['boxes'], half=M['half'], updrafts=M['updrafts'], host=s.lan)

    def load(s, name):
        s.map, s.crates, s.birds, s.rockets, s.hist = name, [], [], [], {}
        for p in s.players: p.bird = None
        s.cast(**s.map_message())

    def send_crates(s): s.cast(t='crates', list=s.crates)

    def loot_roll(s, spot):
        heavy = len(spot) > 3 and s.wmode != 'stealth'
        if s.wmode == 'stealth': g = random.choice((4, 8, 9))
        elif s.wmode == 'chaos': g = 3 if heavy else random.choice((3, 8, 5))
        else: g = random.choice((3, 7) if heavy else random.choices(((4, 8), (2, 5, 6, 9), (3, 7)), (25, 50, 25))[0])
        return [spot[0], spot[1], spot[2], g, TIER[g]]

    def start(s):
        s.load(random.choice(list(MAPS)) if s.map_choice == 'random' else s.map_choice)
        M = s.M
        humans, spots = [p for p in s.players if p.ready], []
        while len(spots) < len(humans):
            c = free_spot(M)
            if all(math.dist(c, o) >= 10 for o in spots): spots.append(c)
        for p, c in zip(humans, spots):
            p.reset()
            p.bird = Bird(*c, p)
        s.birds = [p.bird for p in humans] + [Bird(*free_spot(M)) for _ in range(M['npcs'])]
        random.shuffle(s.birds)  # clients are never told which birds are human
        for b in s.birds: b.coat = random.randrange(4)  # same odds for humans and NPCs
        s.solo = len(humans) == 1
        s.crates = [s.loot_roll(spot) for spot in M['crates']]
        for p in s.players:
            p.send(json.dumps({'t': 'you', 'i': s.birds.index(p.bird) if p.bird else -1}))
        s.send_crates()

    def draw(s, p, g):
        if g and g != p.gun and s.now >= p.stun:
            p.gun, p.ready_at, p.cool = g, s.now + .35, s.now + GUNS[g]['cool']
            p.burst = 0
            p.holster = p.reload = 0
            p.want, p.loaf, p.preen = False, 0, 0
            b = p.bird
            if b: s.cast(t='e', k='draw', i=s.birds.index(b), a=(b.x, b.y + .3, b.z))

    def action(s, p, a):
        b, n = p.bird, s.now
        if s.phase != 'live' or not b or not b.alive or n < p.stun: return
        if a in ('peck', 'coo'): p.loaf = p.preen = 0
        if a == 'loaf': p.loaf, p.preen = n + 3.5, 0
        elif a == 'preen': p.preen, p.loaf = n + 1.1, 0
        elif a == 'peck' and n >= p.peck: p.peck = n + .65
        elif a == 'coo' and n >= p.coo: p.coo = n + .8
        elif a in ('1', '2', 'toggle'):
            g = (p.gun or 1) if a == 'toggle' else 1 if a == '1' else p.sec
            if p.gun and g == p.gun:
                if n >= p.cool: p.holster, p.want, p.burst = n + .4, False, 0
            else: s.draw(p, g)
        elif a == 'switch' and p.sec: s.draw(p, p.sec if p.gun <= 1 else 1)
        elif a == 'holster':
            if p.gun and n >= p.cool: p.holster, p.want, p.burst = n + .4, False, 0
        elif a == 'reload' and p.gun and not p.reload:
            mag, res = p.ammo[p.gun]
            G = GUNS[p.gun]
            if mag < G['mag'] and res: p.reload, p.reload_gun, p.want, p.burst = n + G['rel'], p.gun, False, 0
        elif a == 'loot':
            for c in s.crates:
                if c[3] and math.dist((b.x, b.z), (c[0], c[2])) < 1.8 and abs(b.y - c[1]) < 1.2:
                    g, c[3] = c[3], 0
                    p.sec, p.ammo[g], p.reload = g, [GUNS[g]['mag'], GUNS[g]['res']], 0
                    if p.gun > 1:
                        p.gun, p.ready_at, p.want, p.burst = g, n + .35, False, 0
                        p.cool = max(p.cool, n + GUNS[g]['cool'])
                    s.send_crates()
                    break

    def receive(s, p, m):
        if m['t'] == 'i':
            k, y, e = int(m['k']), float(m['y']), float(m['p'])
            if not (math.isfinite(y) and math.isfinite(e)): return
            new = k & ~p.keys
            p.keys, p.yaw, p.pitch, p.rt = k, y, max(-1.25, min(1.15, e)), int(m['r'])
            p.sw = -1 if m.get('sw') == -1 else 1
            if s.phase == 'live' and p.bird and p.bird.alive:
                if not p.gun and new & 192: s.draw(p, 1)  # first fire or ADS only draws
                elif new & 64 and s.now >= p.stun and not p.reload: p.want = True
        elif m['t'] == 'a': s.action(p, m['a'])
        elif m['t'] == 'cfg':
            if p is not s.host or s.phase != 'lobby': return
            name, mode = m.get('map', s.map_choice), m.get('wmode', s.wmode)
            if name not in (*MAPS, 'random') or mode not in MODES: return
            s.map_choice, s.wmode = name, mode
            if name != 'random' and name != s.map: s.load(name)
            s.lobby()
        elif m['t'] == 'ready' and s.phase == 'lobby':
            p.ready = not p.ready
            s.lobby()

    def human(s, b, p):
        n, k, M = s.now, p.keys, s.M
        if p.reload and n >= p.reload:
            a = p.ammo[p.reload_gun]
            m = min(GUNS[p.reload_gun]['mag'] - a[0], a[1])
            a[0] += m; a[1] -= m; p.reload = 0
        if p.holster and n >= p.holster: p.gun = p.holster = 0
        if n < p.stun: k = 0
        locked = n < p.stun or n < p.peck
        f, r = (k & 1) - (k >> 1 & 1), (k >> 3 & 1) - (k >> 2 & 1)
        c = b.crouch = bool(k & 256)
        sprint = bool(k & 16) and not c and bool(f or r)
        ads = bool(p.gun and k & 128 and not sprint)
        vf = vs = 4.5 if sprint else 2.2
        if p.gun:
            if sprint: vf = vs = 3.9
            elif ads: vf, vs = 1.35 if f > 0 else 1.0, 1.15
            else: vf, vs = 2.2 if f > 0 else 1.65, 1.95
        if c: vf, vs = min(vf, 1.3), min(vs, 1.3)
        l = 0 if locked else math.hypot(f, r)
        fw, rt = (f * vf / l, r * vs / l) if l else (0, 0)
        tvx = math.sin(p.yaw) * fw - math.cos(p.yaw) * rt
        tvz = math.cos(p.yaw) * fw + math.sin(p.yaw) * rt
        g = ground(b.x, b.z, b.y, M['boxes'])
        if sprint: b.brake = True
        elif l or math.hypot(b.vx, b.vz) < .01: b.brake = False
        if b.y > g + .001: acc = 3.5
        elif l: acc = 18 if ads else 14
        else: acc = 32 if b.brake else 20 if ads else 16
        ex, ez = tvx - b.vx, tvz - b.vz
        e = math.hypot(ex, ez)
        m = min(1, acc * DT / e) if e else 0
        b.vx += ex * m; b.vz += ez * m
        x, z = b.x, b.z
        step(b, b.vx * DT, b.vz * DT, M)
        if b.x == x: b.vx = 0.
        if b.z == z: b.vz = 0.
        g = ground(b.x, b.z, b.y, M['boxes'])
        if k & 32 and b.y <= g and not locked: b.vy = 3.5
        updraft(b, M)
        fall(b, M, 9.8 * (.25 if k & 32 and b.vy < 0 else 1))
        g = ground(b.x, b.z, b.y, M['boxes'])
        spd = math.hypot(b.vx, b.vz)
        if not p.gun:
            if spd > .15: b.yaw = turn(b.yaw, math.atan2(b.vx, b.vz), TAU * DT)
        elif ads: b.yaw = turn(b.yaw, p.yaw, 12 * DT)
        else:
            d = (p.yaw - b.yaw + math.pi) % TAU - math.pi
            if abs(d) > .61: b.yaw = turn(b.yaw, p.yaw - math.copysign(.61, d), 6 * DT)
            if spd > .25: b.yaw = turn(b.yaw, p.yaw, 4 * DT)
        if f or r or k & 96 or n < p.stun: p.loaf = p.preen = 0
        b.anim = (PECK if n < p.peck else COO if n < p.coo else RUN if spd > 3.1 or b.y > g + .02 else WALK if spd > .15
                  else LOAF if n < p.loaf else PREEN if n < p.preen else IDLE)
        target = (0., 0., 0.) if n < p.stun else peek_target(b, p, k, sprint, M)
        for name, want in zip(('px', 'py', 'pz'), target):
            now = getattr(b, name)
            setattr(b, name, now + (want - now) * (14 if abs(want) > abs(now) else 12) * DT)
        if p.burst and n >= p.burst_at:
            p.burst -= 1
            p.burst_at = n + GUNS[p.gun]['burst_gap'] if p.gun == 6 else 0
            if p.gun == 6 and n >= p.stun and p.ammo[6][0]:
                p.ammo[6][0] -= 1
                s.shoot(b, p)
            else: p.burst = 0
        # hold a queued shot until the lean is mostly out, so a quick tap does not hit the cover
        if math.dist((b.px, b.py, b.pz), target) > .2 and math.hypot(*target) > .2: return
        if (p.want or (p.gun and GUNS[p.gun].get('auto') and k & 64)) and p.gun and n >= p.ready_at and n >= p.next and not p.reload and n >= p.stun:
            p.want = False
            s.fire(b, p)

    def npc(s, b):
        M = s.M
        b.t -= DT
        if b.t <= 0:
            b.panic, r = False, random.random()
            if r < .22: b.anim, b.t = IDLE, random.uniform(1.5, 4)
            elif r < .52: b.anim, b.t = PECK, .65 * random.randint(1, 3)
            elif r < .80:
                b.anim, b.t = WALK, random.uniform(2, 5)
                if random.random() < .35:
                    x, z = random.choice(M['crumbs'])
                    b.tx, b.tz = x + random.uniform(-1, 1), z + random.random()
                else:
                    a, d = random.uniform(0, TAU), random.uniform(3, 8)
                    b.tx, b.tz = b.x + math.sin(a) * d, b.z + math.cos(a) * d
            elif r < .84: b.anim, b.t = COO, .8
            elif r < .94: b.anim, b.t = LOAF, 3.5
            else: b.anim, b.t = PREEN, 1.1
        if b.panic and b.anim == RUN:
            b.zig -= DT
            if b.zig <= 0:  # zig-zag: alternate sides of the flee heading
                b.zig, b.side = random.uniform(.6, 1.1), -b.side
                a = b.flee + b.side * random.uniform(.25, .85)
                b.tx, b.tz = b.x + math.sin(a) * 9, b.z + math.cos(a) * 9
        bait = min((r for r in s.rockets if r['kind'] == 'bomb' and math.dist((b.x, b.y, b.z), r['pos']) < 7),
                   key=lambda r: math.dist((b.x, b.z), (r['pos'][0], r['pos'][2])), default=None)
        if bait and not b.panic:  # free bread
            b.tx, b.tz, b.t = bait['pos'][0], bait['pos'][2], .3
            b.anim = WALK if math.hypot(b.tx - b.x, b.tz - b.z) > .5 else PECK
        elif M['updrafts'] and b.y < 1 and not b.vy:  # stuck in an alley: head for a vent
            x, z = min(M['updrafts'], key=lambda u: math.dist((b.x, b.z), u[:2]))[:2]
            b.tx, b.tz, b.t, b.anim = x, z, .5, WALK
        if b.anim in (WALK, RUN):
            b.yaw = turn(b.yaw, math.atan2(b.tx - b.x, b.tz - b.z), TAU * DT)
            v, x, z = (4.5 if b.anim == RUN else 2.2) * DT, b.x, b.z
            step(b, math.sin(b.yaw) * v, math.cos(b.yaw) * v, M)
            # calm birds do not walk off ledges
            if M['updrafts'] and not b.panic and not b.vy and b.y > 1 and b.y - ground(b.x, b.z, b.y, M['boxes']) > .5:
                b.x, b.z, b.t = x, z, 0
            if math.hypot(b.x - x, b.z - z) < v * .3 or math.hypot(b.tx - b.x, b.tz - b.z) < .5:
                if b.panic: b.tx, _, b.tz = free_spot(M)
                else: b.t = 0
        updraft(b, M)
        if not b.vy: b.riding = False
        elif (not b.riding and b.vy > 0 and b.y >= 3.9
              and any(math.hypot(b.x - x, b.z - z) < r for x, z, r, _, _ in M['updrafts'])):
            b.tx, _, b.tz = free_spot(M)  # steer off the vent onto a roof
            b.anim, b.t, b.panic, b.riding = RUN, 1.5, False, True
        if b.vy or b.y > ground(b.x, b.z, b.y, M['boxes']): fall(b, M, 6)
        else: b.y = ground(b.x, b.z, b.y, M['boxes'])

    def scare(s, x, z, radius=18):
        for b in s.birds:
            if b.alive and not b.p and math.dist((x, z), (b.x, b.z)) < radius:
                a = math.atan2(b.x - x, b.z - z) + random.uniform(-.6, .6)
                b.anim, b.t, b.panic = RUN, random.uniform(2.5, 4), True
                b.tx, b.tz = b.x + math.sin(a) * 12, b.z + math.cos(a) * 12
                b.flee, b.zig = a, random.uniform(.6, 1.1)
                if b.y <= ground(b.x, b.z, b.y, s.M['boxes']) and random.random() < .25: b.vy = random.uniform(1.8, 3.2)

    def fire(s, b, p):
        g, n = p.gun, s.now
        a, G = p.ammo[g], GUNS[g]
        if not a[0]: return s.action(p, 'reload')
        if G.get('kind') != 'melee': a[0] -= 1
        p.next, p.cool, p.holster = n + G['gap'], n + G['cool'], 0
        p.loaf = p.preen = 0
        if G.get('kind') not in ('melee', 'bomb'): p.smoked, p.smoked_gun = n + G['cool'], g
        if G.get('burst'): p.burst, p.burst_at = G['burst'] - 1, n + G['burst_gap']
        s.shoot(b, p)

    def trace(s, b, o, d, rt):
        """Hitscan with lag compensation: (distance, target, was_head)."""
        boxes = s.M['boxes']
        reach = min([ray_box(o, d, c) for c in boxes] + [-o[1] / d[1] if d[1] < 0 else 80])
        past, hit, head_hit = s.hist.get(rt), None, False
        for i, t in enumerate(s.birds):
            if t is b or not t.alive: continue
            x, h, z, yaw = past[i] if past else s.pose(t)
            head = ray_ball(o, d, (x + math.sin(yaw) * .17, h + .45, z + math.cos(yaw) * .17), .13)
            body = ray_ball(o, d, (x, h + .25, z), .25)
            if min(head, body) < reach: reach, hit, head_hit = min(head, body), t, head <= body
        return reach, hit, head_hit

    def shoot(s, b, p):
        g, n = p.gun, s.now
        G, boxes, kind = GUNS[g], s.M['boxes'], GUNS[g].get('kind')
        me, fx, fz = s.birds.index(b), math.sin(p.yaw), math.cos(p.yaw)
        sh = p.sw * (.38 if p.keys & 128 else .35)
        o = (b.x + b.px - math.cos(p.yaw) * sh, b.y + b.py + (.38 if b.crouch else .55), b.z + b.pz + math.sin(p.yaw) * sh)
        c = (b.x + b.px, o[1], b.z + b.pz)  # keep the muzzle out of walls
        v = [o[i] - c[i] for i in range(3)]
        length = math.hypot(*v)
        if length:
            u = [i / length for i in v]
            wall = min(ray_box(c, u, x) for x in boxes)
            if wall < length: o = tuple(c[i] + u[i] * max(0, wall - .08) for i in range(3))
        start = (b.x + b.px - math.cos(p.yaw) * sh * .5, b.y + b.py + (.30 if b.crouch else .44), b.z + b.pz + math.sin(p.yaw) * sh * .5)
        if kind == 'melee': return s.swing(b, p, me, fx, fz)
        b.vx -= fx * G['recoil']; b.vz -= fz * G['recoil']
        if g in (1, 5): b.vy = max(b.vy, 1.3)
        elif g == 3: b.vy = 4.2
        if kind != 'bomb': s.scare(b.x, b.z, G['scare'])  # bread must not frighten its own audience
        spread = G['spread'] * (.8 if b.crouch else 1) * (G.get('ads_mult', .45) if p.keys & 128 else 1)
        def aim():
            y, e = p.yaw + random.gauss(0, spread), p.pitch + random.gauss(0, spread)
            return math.sin(y) * math.cos(e), math.sin(e), math.cos(y) * math.cos(e)
        if kind:
            d = aim()
            vel = [c * 28 for c in d] if kind == 'rocket' else [d[0] * 15, d[1] * 15 + 3.8, d[2] * 15]
            s.ids += 1
            s.rockets.append(dict(id=s.ids, kind=kind, g=g, pos=list(o), vel=vel, owner=b, end=n + (3 if kind == 'rocket' else 1.5), bounces=0, rest=False))
            return s.cast(t='e', k=kind, id=s.ids, i=me, a=o, v=vel)
        ends, marks, hurt = [], [], {}
        for pellet in range(G.get('pellets', 1)):
            d = aim()
            reach, t, head = s.trace(b, o, d, p.rt)
            end = [o[i] + d[i] * reach for i in range(3)]
            ends.append(end)
            marks.append('bird' if t else surface_at(end, s.map))
            if t:
                dmg = G['head' if head else 'body']
                if 'drop' in G:
                    near, far = G['drop']
                    dmg *= 1 - .65 * max(0, min(1, (reach - near) / (far - near)))
                total = hurt.setdefault(t, [0, d])
                total[0] += dmg
        s.cast(t='e', k='shot', g=g, i=me, m=next((x for x in marks if x), ''), marks=marks, a=start, b=ends[0], ends=ends)
        for t, (dmg, d) in hurt.items():  # one hit, stun or death per bird however many pellets
            s.damage(t, round(dmg), b, (d[0] * 4, random.uniform(3.2, 5.5), d[2] * 4), g)

    def swing(s, b, p, me, fx, fz):
        G = GUNS[9]
        at, near = s.chest(b), None
        for t in s.birds:
            if t is b or not t.alive: continue
            q = s.chest(t)
            dx, dy, dz = (q[i] - at[i] for i in range(3))
            u = math.hypot(dx, dz)
            if u < G['reach'] + .2 and abs(dy) < .8 and dx * fx + dz * fz > u * .5 and (not near or u < near[0]):
                d = (dx / (u or 1), 0, dz / (u or 1))
                if min(ray_box(at, d, c) for c in s.M['boxes']) >= u: near = u, t
        s.scare(b.x, b.z, G['scare'])
        s.cast(t='e', k='swing', i=me, a=at, hit=bool(near))
        if not near: return
        t = near[1]
        if t.p: t.vx += fx * 6.5; t.vz += fz * 6.5; t.vy = 3.2
        s.damage(t, G['body'], b, (fx * 6, 4.5, fz * 6), 9)
        if t.p and t.alive: s.push(t, fx * 6.5, 3.2, fz * 6.5)

    def push(s, t, vx, vy, vz):
        t.p.send(json.dumps({'t': 'e', 'k': 'push', 'v': [vx, vy, vz]}))

    def pose(s, b):
        return b.x + b.px, b.y + b.py - .12 * b.crouch, b.z + b.pz, b.yaw

    def damage(s, t, dmg, by, v=None, g=1):
        if not t.alive: return
        x, h, z, _ = s.pose(t)
        p, at = by.p, (x, h + .3, z)
        if t.p:
            t.hp -= dmg
            if t.hp > 0: return s.cast(t='e', k='hit', a=at)
            if t is not by:
                p.kills += 1
                if g in p.ammo:
                    if g == 8: p.ammo[g][0] = min(2, p.ammo[g][0] + 1)
                    else: p.ammo[g][1] += BONUS.get(g, 0)
                p.send(json.dumps({'t': 'e', 'k': 'sting'}))
        else:
            p.oops += 1
            p.stun, p.want, p.burst = s.now + 2, False, 0
            by.vy = 2.6  # startled hop
            s.cast(t='e', k='oops', i=s.birds.index(by))
        t.alive, t.hp = False, 0
        s.cast(t='e', k='die', i=s.birds.index(t), a=at, v=v or (0, 4, 0))

    def chest(s, b):
        x, h, z, _ = s.pose(b)
        return x, h + .3, z

    def fly(s):
        M = s.M
        def solid(q): return any(abs(q[0] - c[0]) < c[2] and abs(q[2] - c[1]) < c[3] and c[4] <= q[1] <= c[5] for c in M['boxes'])
        for r in s.rockets[:]:
            pos, vel = r['pos'], r['vel']
            rocket, hit, bounced = r['kind'] == 'rocket', False, False
            for _ in range(0 if r['rest'] else 4):
                if not rocket: vel[1] -= 9.8 * DT / 4
                for i in range(3):
                    pos[i] += vel[i] * DT / 4
                    wall = solid(pos) or (pos[1] <= 0 if i == 1 else abs(pos[i]) > M['half'])
                    if not wall: continue
                    if rocket: hit = True
                    else:  # one soft bounce, then it sits
                        pos[i] -= vel[i] * DT / 4
                        r['bounces'] += 1
                        if r['bounces'] > 1:
                            vel[:] = 0, 0, 0
                            r['rest'] = bounced = True  # one last event with the resting spot
                            break
                        else:
                            vel[i] = -vel[i]
                            vel[:] = (c * .4 for c in vel)
                            bounced = True
                if rocket and any(t is not r['owner'] and t.alive and math.dist(pos, s.chest(t)) < .4 for t in s.birds): hit = True
                if hit or r['rest']: break
            if bounced: s.cast(t='e', k='bounce', id=r['id'], a=pos, v=vel)
            if not (hit or s.now > r['end']): continue
            s.rockets.remove(r)
            g, G = r['g'], GUNS[r['g']]
            s.cast(t='e', k='boom', id=r['id'], g=g, a=pos)
            s.scare(pos[0], pos[2], G['scare'])
            radius = 4.5 if rocket else 3.8
            for t in s.birds:
                if not t.alive: continue
                at = s.chest(t)
                u = math.dist(pos, at)
                if u >= radius: continue
                dmg = (150 if u < .6 else 110 - 70 * u / 4.5) if rocket else 85 - 60 * u / 3.8
                k = 6 / max(u, .5) if u else 0
                s.damage(t, round(dmg), r['owner'], ((at[0] - pos[0]) * k, random.uniform(3.2, 5.5), (at[2] - pos[2]) * k), g)
                if t.p and t.alive:  # survivors get shoved
                    k = (6.0 if rocket else 4.0) / max(u, .5)
                    vx, vy, vz = (at[0] - pos[0]) * k, 3.2 if rocket else 2.5, (at[2] - pos[2]) * k
                    t.vx += vx; t.vz += vz; t.vy = max(t.vy, vy)
                    s.push(t, vx, vy, vz)

    def update(s):
        s.now += DT
        s.tick += 1
        n = s.now
        if s.phase == 'lobby':
            ready = sum(p.ready for p in s.players)
            if ready < s.min: s.auto = 0
            elif not s.auto: s.auto = n + 20
            left = math.ceil(s.auto - n) if s.auto else None
            if left != s.sec_left:
                s.sec_left = left
                s.lobby()
            # start when everyone is ready, or 20 s after enough players are
            if ready >= s.min and (ready == len(s.players) or n >= s.auto):
                s.auto, s.sec_left = 0, None
                s.phase, s.until = 'count', n + 3
                s.start()
                s.lobby()
            return
        if s.phase == 'end':
            if n >= s.until:
                s.phase = 'lobby'
                for p in s.players: p.ready = False
                s.lobby()
            return
        if s.phase == 'count' and n >= s.until:
            s.phase, s.until = 'live', n + ROUND
            s.lobby()
        if s.phase == 'live':
            for b in s.birds:
                if b.alive: s.human(b, b.p) if b.p else s.npc(b)
            s.fly()
            alive = [b.p for b in s.birds if b.p and b.alive]
            if len(alive) <= (0 if s.solo else 1) or n >= s.until:
                slow = n < s.until and len(alive) == 1  # a last bird standing, not the clock
                timed_out = n >= s.until
                s.phase, s.until = 'end', n + 8
                top = max((p.kills for p in alive), default=0)
                best = [p for p in alive if p.kills == top]
                winner = best[0].name if len(best) == 1 else 'Nobody'
                if timed_out and len(best) > 1: winner = 'Draw: ' + ', '.join(p.name for p in best)
                s.cast(t='end', slow=slow, winner=winner,
                       rows=[[b.p.name, b.p.kills, b.p.oops, b.alive] for b in s.birds if b.p])
        data = bytearray(struct.pack('<BI', 1, s.tick))
        for b in s.birds:
            q = b.p if b.p and b.p.gun else None  # holstered aim is never sent
            pitch = max(-125, min(115, round(q.pitch * 100))) if q else 0
            rel = max(-126, min(126, round(((q.yaw - b.yaw + math.pi) % TAU - math.pi) * 40))) if q else 0
            peek = [max(-100, min(100, round(v * 100))) for v in (b.px, b.py, b.pz)]
            meta = b.coat
            if b.alive:
                if b.p and b.p.gun and b.p.gun == b.p.smoked_gun and b.p.smoked > n: meta |= 4    # smoking barrel
                if b.p and b.p.stun > n: meta |= 8
                if b.hp <= 40: meta |= 16
                if math.hypot(b.px, b.py, b.pz) > .05: meta |= 32
            data += struct.pack('<4h5b3B', int(b.x * 100), int(b.y * 100), int(b.z * 100), int(b.yaw * 1000), pitch, rel, *peek,
                                b.anim if b.alive else DEAD, (b.p.gun if b.p else 0) | (128 if b.crouch else 0), meta)
        data = bytes(data)
        s.hist[s.tick] = [s.pose(b) for b in s.birds]
        s.hist.pop(s.tick - 30, None)
        for p in s.players:
            p.send(data)
            if s.tick % 3: continue
            m, b = {'t': 'me', 'left': max(0, s.until - n)}, p.bird
            if b:
                g = p.gun or 1
                m.update(rl=bool(p.reload), sec=p.sec, hp=max(0, round(b.hp)), gun=p.gun, mag='∞' if g == 9 else p.ammo[g][0], res=p.ammo[g][1], inf=g == 9,
                         coolMax=GUNS[p.gun]['cool'] if p.gun else 3.5,
                         cool=max(0, p.cool - n), stun=max(0, p.stun - n))
            p.send(json.dumps(m))

    async def run(s):
        loop = asyncio.get_running_loop()
        due = loop.time()
        while s.players:
            s.update()
            due = max(due + DT, loop.time() - .1)
            await asyncio.sleep(max(0, due - loop.time()))

def lan_ip():
    with sk.socket(sk.AF_INET, sk.SOCK_DGRAM) as u:
        try:
            u.connect(('10.255.255.255', 1))
            return u.getsockname()[0]
        except OSError: return '127.0.0.1'

async def three(_): return web.FileResponse(Path(__file__).with_name('three.min.js'))

async def socket(req):
    ws = web.WebSocketResponse(compress=False, heartbeat=20, max_msg_size=1024)
    await ws.prepare(req)
    code = (req.query.get('room') or '').strip()[:8].lower() or 'park'
    solo = req.query.get('practice') == '1'
    if solo: code = f'~{random.randrange(10**6)}'
    room = ROOMS.get(code) or ROOMS.setdefault(code, Room())
    if solo: room.min = 1
    if len(room.players) >= 8:
        await ws.send_str('{"t":"full"}')
        await ws.close()
        return ws
    p = Player(req.query.get('name', '')[:12] or 'Agent')
    room.lan = f'{lan_ip()}:8080'
    room.join(p)
    if not room.task or room.task.done(): room.task = asyncio.create_task(room.run())
    p.send(json.dumps(room.map_message()))
    if room.crates: p.send(json.dumps({'t': 'crates', 'list': room.crates}))
    room.lobby()

    async def writer():
        while True:
            m = await p.q.get()
            await (ws.send_bytes(m) if isinstance(m, bytes) else ws.send_str(m))
    w = asyncio.create_task(writer())
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT: continue
            try: room.receive(p, json.loads(msg.data))
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError): pass
    finally:
        w.cancel()
        room.leave(p)
        if not room.players: ROOMS.pop(code, None)
    return ws

async def index(_): return web.FileResponse(Path(__file__).with_name('index.html'))

# optional static folders next to server.py; either or both may be missing
ROOT = Path(__file__).resolve().parent
STATIC_DIRS = ('vendor', 'assets')
MIME = {'.glb': 'model/gltf-binary', '.hdr': 'application/octet-stream', '.webp': 'image/webp', '.ktx2': 'image/ktx2'}
for ext, kind in MIME.items(): mimetypes.add_type(kind, ext)

async def static_headers(req, res):
    if not req.path.startswith(tuple(f'/{d}/' for d in STATIC_DIRS)): return
    res.headers['Access-Control-Allow-Origin'] = '*'  # lets a page on another origin use ?assets=
    if res.status not in (200, 206, 304): return
    # the manifest is revalidated every time, so newly added assets show up at once
    res.headers['Cache-Control'] = 'no-cache' if req.path.endswith('/manifest.json') else 'public, max-age=86400'
    # set here because some aiohttp versions ignore the global mimetypes table
    kind = MIME.get(Path(req.path).suffix.lower())
    if kind and res.status != 304: res.headers['Content-Type'] = kind

def add_static(app):
    for name in STATIC_DIRS:
        folder = (ROOT / name).resolve()
        if folder.is_dir(): app.add_routes([web.static(f'/{name}', folder)])  # aiohttp blocks traversal
    app.on_response_prepare.append(static_headers)

if __name__ == '__main__':
    try:
        import uvloop
        uvloop.install()
    except ImportError:
        pass
    app = web.Application()
    app.add_routes([web.get('/', index), web.get('/ws', socket), web.get('/three.min.js', three)])
    add_static(app)
    print(f'Players on the same Wi-Fi open:  http://{lan_ip()}:8080')
    web.run_app(app, port=8080)
