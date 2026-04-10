import board, busio, displayio, terminalio, time, json, wifi, socketpool, asyncio
import rtc, microcontroller, pwmio
import adafruit_displayio_ssd1306
import adafruit_ds3231
from adafruit_display_text import label
from digitalio import DigitalInOut, Pull
from adafruit_httpserver import Server, Request, Response, POST, GET, Redirect

try: from i2cdisplaybus import I2CDisplayBus
except ImportError: from displayio import I2CDisplay as I2CDisplayBus

displayio.release_displays()
time.sleep(0.1)

# --- Hardware Setup ---
try: i2c = busio.I2C(board.GPIO9, board.GPIO8) 
except ValueError: microcontroller.reset()

ds = adafruit_ds3231.DS3231(i2c)
try:
    if ds.datetime.tm_year > 2000: rtc.RTC().datetime = ds.datetime
except: pass

display_bus = I2CDisplayBus(i2c, device_address=0x3C)
oled = adafruit_displayio_ssd1306.SSD1306(display_bus, width=128, height=32)
buzzer = pwmio.PWMOut(board.GPIO12, duty_cycle=0, frequency=440, variable_frequency=True)

# --- State Management ---
class State:
    tasks =[]
    screen = 0           
    fmt_12h = True       
    hotspot_on = True
    ap_ssid = "SmartDesk"; ap_pass = "12345678"
    
    volume = 50          
    brightness = 100     
    
    main_scroll_idx = 0; agenda_idx = 0       
    last_activity = time.monotonic()
    
    pomo_work_m = 25; pomo_break_m = 5; pomo_remain_s = 25 * 60; pomo_state = 0       
    sw_running = False; sw_elapsed_s = 0
    
    focus_lifetime = 0; stats_d = {}; stats_m = {} 
    remind_m = 60; last_remind_ts = time.monotonic()
    popup_until = 0; popup_msg1 = ""; popup_msg2 = ""
    ss_timeout_s = 300; ss_x = 0; ss_y = 10; ss_dx = 1; ss_dy = 1

gs = State()

def load_data():
    try:
        with open("/settings.json", "r") as f:
            d = json.load(f)
            for k in["fmt_12h", "pomo_work_m", "pomo_break_m", "remind_m", "focus_lifetime", "ss_timeout_s", "ap_ssid", "ap_pass", "volume", "brightness"]:
                if k in d: setattr(gs, k, d[k])
            gs.stats_d = d.get("stats_d", {}); gs.stats_m = d.get("stats_m", {})
    except: pass
    try:
        with open("/tasks.json", "r") as f: gs.tasks = json.load(f)
    except: gs.tasks =[]
    if gs.pomo_state == 0: gs.pomo_remain_s = gs.pomo_work_m * 60

def prune_dict(d, limit):
    if len(d) > limit:
        keys = sorted(list(d.keys()))
        return {k: d[k] for k in keys[-limit:]}
    return d

def save_data():
    try:
        gs.stats_d = prune_dict(gs.stats_d, 30); gs.stats_m = prune_dict(gs.stats_m, 12) 
        with open("/settings.json", "w") as f:
            json.dump({"fmt_12h": gs.fmt_12h, "pomo_work_m": gs.pomo_work_m, "pomo_break_m": gs.pomo_break_m,
                       "remind_m": gs.remind_m, "focus_lifetime": gs.focus_lifetime, "ss_timeout_s": gs.ss_timeout_s, 
                       "stats_d": gs.stats_d, "stats_m": gs.stats_m, "ap_ssid": gs.ap_ssid, "ap_pass": gs.ap_pass,
                       "volume": gs.volume, "brightness": gs.brightness}, f)
        with open("/tasks.json", "w") as f: json.dump(gs.tasks, f)
    except: pass

load_data()

# --- Async Sound Engine ---
sound_lock = asyncio.Lock()
async def play_sfx(s_type):
    if gs.volume == 0 or sound_lock.locked(): return
    async with sound_lock:
        dc = int(32768 * (gs.volume / 100.0))
        try:
            if s_type == 'click':
                buzzer.frequency = 1200; buzzer.duty_cycle = dc; await asyncio.sleep(0.03)
            elif s_type == 'toggle':
                buzzer.frequency = 800; buzzer.duty_cycle = dc; await asyncio.sleep(0.08)
                buzzer.frequency = 1200; await asyncio.sleep(0.08)
            elif s_type == 'reset':
                buzzer.frequency = 400; buzzer.duty_cycle = dc; await asyncio.sleep(0.15)
            elif s_type == 'work_done':
                for f in[523, 659, 783, 1046]: buzzer.frequency = f; buzzer.duty_cycle = dc; await asyncio.sleep(0.12)
            elif s_type == 'break_done':
                for f in[1046, 783, 1046]: buzzer.frequency = f; buzzer.duty_cycle = dc; await asyncio.sleep(0.12)
            elif s_type == 'remind':
                for _ in range(2): 
                    buzzer.frequency = 2000; buzzer.duty_cycle = dc; await asyncio.sleep(0.1)
                    buzzer.duty_cycle = 0; await asyncio.sleep(0.05)
        finally:
            buzzer.duty_cycle = 0

# --- Clean Button Debouncer ---
class BtnState:
    def __init__(self, pin_no):
        self.pin = DigitalInOut(pin_no); self.pin.pull = Pull.UP
        self.last = True; self.press_t = 0; self.long_t = False
    def read(self):
        curr = self.pin.value; now = time.monotonic(); action = None
        if not curr and self.last: self.press_t = now; self.long_t = False
        elif not curr and not self.last: 
            if not self.long_t and (now - self.press_t) > 0.7: action = 'LONG'; self.long_t = True
        elif curr and not self.last: 
            if not self.long_t and (now - self.press_t) > 0.05: action = 'SINGLE'
        self.last = curr; return action

b1 = BtnState(board.GPIO13) 
b2 = BtnState(board.GPIO14) 
b3 = BtnState(board.GPIO15) 

# --- Display Framework ---
pal = displayio.Palette(2); pal[0] = 0x000000; pal[1] = 0xFFFFFF
main_group = displayio.Group(); oled.root_group = main_group
l1 = label.Label(terminalio.FONT, text="", x=0, y=4)
l2 = label.Label(terminalio.FONT, text="", x=0, y=16)
l3 = label.Label(terminalio.FONT, text="", x=0, y=28)
main_group.append(l1); main_group.append(l2); main_group.append(l3)

ss_group = displayio.Group()
ss_l1 = label.Label(terminalio.FONT, text="", x=0, y=10); ss_l2 = label.Label(terminalio.FONT, text="", x=0, y=22)
ss_group.append(ss_l1); ss_group.append(ss_l2)

pop_group = displayio.Group()
pop_bg_bmp = displayio.Bitmap(128, 32, 2); pop_bg_bmp.fill(1); pop_tg = displayio.TileGrid(pop_bg_bmp, pixel_shader=pal, x=0, y=0)
pop_l1 = label.Label(terminalio.FONT, text="", x=0, y=8); pop_l2 = label.Label(terminalio.FONT, text="", x=0, y=22)
pop_group.append(pop_tg); pop_group.append(pop_l1); pop_group.append(pop_l2)

def trigger_popup(msg1, msg2, dur=10):
    gs.popup_msg1 = msg1; gs.popup_msg2 = msg2; gs.popup_until = time.monotonic() + dur; gs.last_activity = time.monotonic()

# --- Web Server ---
wifi.radio.start_ap(gs.ap_ssid, gs.ap_pass)
server = Server(socketpool.SocketPool(wifi.radio))

@server.route("/generate_204")
@server.route("/hotspot-detect.html")
@server.route("/fwlink")
def cp_redirect(req): return Redirect(req, "/")

@server.route("/")
def root(req):
    try:
        with open("/index.html", "r") as f: return Response(req, f.read(), content_type="text/html")
    except: return Response(req, "Upload index.html", content_type="text/plain")

@server.route("/api/sync", POST)
def sync(req):
    d = json.loads(req.body)
    new_time = time.struct_time((d['y'], d['mo'], d['d'], d['h'], d['m'], d['s'], d['w'], -1, -1))
    rtc.RTC().datetime = new_time; ds.datetime = new_time; save_data()
    return Response(req, '{"status":"OK"}')

@server.route("/api/data", GET)
def get_data(req):
    n = rtc.RTC().datetime; d_key = f"{n.tm_year}-{n.tm_mon:02d}-{n.tm_mday:02d}"
    h = gs.focus_lifetime // 60
    rank = "Novice Learner" if h<50 else "Dedicated Scholar" if h<150 else "Seasoned Expert" if h<300 else "Master Academic" if h<600 else "Grandmaster"
    payload = {"tasks": gs.tasks, "fmt_12h": gs.fmt_12h, "ap_ssid": gs.ap_ssid, "ap_pass": gs.ap_pass, "volume": gs.volume, "brightness": gs.brightness,
               "pomo_work_m": gs.pomo_work_m, "pomo_break_m": gs.pomo_break_m, "remind_m": gs.remind_m, "ss_timeout_s": gs.ss_timeout_s, 
               "focus_today": gs.stats_d.get(d_key, 0), "focus_lifetime": gs.focus_lifetime, "rank": rank, "stats_d": gs.stats_d, "stats_m": gs.stats_m}
    return Response(req, json.dumps(payload), content_type="application/json")

@server.route("/api/save", POST)
def save_web(req):
    d = json.loads(req.body)
    for k in["fmt_12h", "tasks", "pomo_work_m", "pomo_break_m", "remind_m", "ss_timeout_s", "volume", "brightness"]:
        if k in d: setattr(gs, k, d[k])
    if "ap_ssid" in d: gs.ap_ssid = d["ap_ssid"]; gs.ap_pass = d["ap_pass"]
    if gs.pomo_state == 0: gs.pomo_remain_s = gs.pomo_work_m * 60
    save_data(); return Response(req, '{"status":"OK"}')

async def captive_dns():
    pool = socketpool.SocketPool(wifi.radio); sock = pool.socket(pool.AF_INET, pool.SOCK_DGRAM)
    sock.setblocking(False); sock.bind(('', 53))
    ip_bytes = bytes(map(int, str(wifi.radio.ipv4_address_ap).split('.'))); buf = bytearray(512)
    while True:
        try:
            size, addr = sock.recvfrom_into(buf)
            if size >= 12:
                resp = buf[:2] + b'\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00'
                q_end = 12
                while buf[q_end] != 0 and q_end < size: q_end += buf[q_end] + 1
                q_end += 5
                resp += buf[12:q_end] + b'\xC0\x0C\x00\x01\x00\x01\x00\x00\x00\x3C\x00\x04' + ip_bytes
                sock.sendto(resp, addr)
        except OSError: pass
        await asyncio.sleep(0.05)

# --- 3-Button Smart Input System ---
async def hardware_inputs():
    while True:
        a1 = b1.read(); a2 = b2.read(); a3 = b3.read()
        
        if a1 or a2 or a3:
            gs.last_activity = time.monotonic(); gs.popup_until = 0
            if a1=='SINGLE' or a2=='SINGLE' or a3=='SINGLE': asyncio.create_task(play_sfx('click'))

        # === BUTTON 1 ===
        if a1 == 'SINGLE':
            gs.screen = (gs.screen + 1) % 5
            gs.main_scroll_idx = 0; gs.agenda_idx = 0
        elif a1 == 'LONG':
            if gs.screen == 2:
                gs.pomo_state = 1 if gs.pomo_state==0 else 3 if gs.pomo_state==2 else 0 if gs.pomo_state==1 else 2
                asyncio.create_task(play_sfx('toggle'))

        # === BUTTON 2 & 3 ===
        if a2 == 'SINGLE' or a3 == 'SINGLE':
            diff = 1 if a2 == 'SINGLE' else -1
            if gs.screen == 0: gs.main_scroll_idx = max(0, gs.main_scroll_idx + diff * 2)
            elif gs.screen == 1: gs.agenda_idx = max(0, gs.agenda_idx - diff) 
            elif gs.screen == 2: 
                cm = 5 * diff
                if gs.pomo_state == 0: gs.pomo_work_m = max(5, min(120, gs.pomo_work_m + cm)); gs.pomo_remain_s = gs.pomo_work_m * 60
                elif gs.pomo_state == 2: gs.pomo_break_m = max(1, min(30, gs.pomo_break_m + cm)); gs.pomo_remain_s = gs.pomo_break_m * 60
                elif gs.pomo_state in [1, 3]: gs.pomo_remain_s = max(60, gs.pomo_remain_s + (cm * 60))
                save_data()
            elif gs.screen == 3: 
                gs.sw_running = not gs.sw_running; asyncio.create_task(play_sfx('toggle'))
            elif gs.screen == 4: # FAST WiFi Toggle via Single Press 2 or 3!
                gs.hotspot_on = not gs.hotspot_on
                if gs.hotspot_on: wifi.radio.start_ap(gs.ap_ssid, gs.ap_pass)
                else: wifi.radio.stop_ap()
                # Update text directly for zero-latency UI update
                l1.text = f"Wi:{gs.ap_ssid} [{'ON' if gs.hotspot_on else 'OFF'}]"
                l3.text = f"IP:{wifi.radio.ipv4_address_ap if gs.hotspot_on else '---'}"
                asyncio.create_task(play_sfx('toggle'))

        if a2 == 'LONG' or a3 == 'LONG':
            if gs.screen == 2: 
                gs.pomo_state = 0 if gs.pomo_state in[0,1] else 2
                gs.pomo_remain_s = (gs.pomo_work_m if gs.pomo_state==0 else gs.pomo_break_m) * 60
                asyncio.create_task(play_sfx('reset'))
            elif gs.screen == 3: 
                gs.sw_elapsed_s = 0; gs.sw_running = False
                asyncio.create_task(play_sfx('reset'))

        await asyncio.sleep(0.02)

async def timing_loops():
    while True:
        n = rtc.RTC().datetime
        oled.brightness = 0.1 if (n.tm_hour >= 22 or n.tm_hour < 7) else (gs.brightness / 100.0)

        if gs.sw_running: gs.sw_elapsed_s += 1

        if gs.pomo_state in[1, 3]:
            gs.pomo_remain_s -= 1
            if gs.pomo_remain_s <= 0:
                if gs.pomo_state == 1:
                    d_key = f"{n.tm_year}-{n.tm_mon:02d}-{n.tm_mday:02d}"
                    gs.stats_d[d_key] = gs.stats_d.get(d_key, 0) + gs.pomo_work_m
                    gs.focus_lifetime += gs.pomo_work_m; save_data()
                    gs.pomo_state = 2; gs.pomo_remain_s = gs.pomo_break_m * 60
                    trigger_popup("WORK DONE!", "Take a Break")
                    asyncio.create_task(play_sfx('work_done'))
                elif gs.pomo_state == 3:
                    gs.pomo_state = 0; gs.pomo_remain_s = gs.pomo_work_m * 60
                    trigger_popup("BREAK OVER", "Back to Focus")
                    asyncio.create_task(play_sfx('break_done'))

        if gs.remind_m > 0 and (time.monotonic() - gs.last_remind_ts) >= (gs.remind_m * 60):
            gs.last_remind_ts = time.monotonic()
            trigger_popup("DRINK WATER!", "Stretch & Walk")
            asyncio.create_task(play_sfx('remind'))

        await asyncio.sleep(1.0)

def get_today_tasks():
    n = rtc.RTC().datetime; now_str = f"{n.tm_year}-{n.tm_mon:02d}-{n.tm_mday:02d}"
    today =[]
    for t in gs.tasks:
        if t.get('sd', "") <= now_str <= t.get('ed', "2099-12-31"):
            if n.tm_wday in t.get('d',[]):
                try:
                    sh, sm = map(int, t['s'].split(':')); eh, em = map(int, t['e'].split(':'))
                    today.append({'n': t['n'], 's': t['s'], 'e': t['e'], 'start_m': sh*60+sm, 'end_m': eh*60+em})
                except: pass
    return sorted(today, key=lambda x: x['start_m'])

async def refresh_display():
    days_3 =["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    while True:
        inactivity = time.monotonic() - gs.last_activity
        if inactivity > max(7200, gs.ss_timeout_s * 3): 
            oled.root_group = displayio.Group(); await asyncio.sleep(1); continue
            
        if inactivity > gs.ss_timeout_s:
            n = rtc.RTC().datetime; oled.root_group = ss_group
            h = n.tm_hour % 12 if gs.fmt_12h else n.tm_hour; h = 12 if (gs.fmt_12h and h == 0) else h
            ss_l1.text = f"{h:02d}:{n.tm_min:02d}"
            ss_l2.text = f"{days_3[n.tm_wday]} {n.tm_mday:02d}/{n.tm_mon:02d}"
            gs.ss_x += gs.ss_dx; gs.ss_y += gs.ss_dy
            if gs.ss_x <= 0 or gs.ss_x >= 35: gs.ss_dx *= -1
            if gs.ss_y <= 2 or gs.ss_y >= 10: gs.ss_dy *= -1
            ss_l1.x = gs.ss_x; ss_l1.y = gs.ss_y; ss_l2.x = gs.ss_x; ss_l2.y = gs.ss_y + 12
            await asyncio.sleep(0.1); continue

        if time.monotonic() < gs.popup_until:
            oled.root_group = pop_group; pal[0], pal[1] = pal[1], pal[0]
            pop_l1.text = gs.popup_msg1; pop_l2.text = gs.popup_msg2
            pop_l1.x = max(0, 64 - (len(gs.popup_msg1) * 3)); pop_l2.x = max(0, 64 - (len(gs.popup_msg2) * 3))
            pop_l1.color_index = 0; pop_l2.color_index = 0
            await asyncio.sleep(0.3); continue
        
        pal[0] = 0x000000; pal[1] = 0xFFFFFF; oled.root_group = main_group
        n = rtc.RTC().datetime
        
        if gs.screen == 0: 
            h = n.tm_hour % 12 if gs.fmt_12h else n.tm_hour; h = 12 if (gs.fmt_12h and h == 0) else h
            t_s = f"{h:02d}:{n.tm_min:02d}{'a' if gs.fmt_12h and n.tm_hour<12 else 'p' if gs.fmt_12h else ''}"
            tp_s = f"{int(ds.temperature)}C"; d_s = days_3[n.tm_wday]
            sp1 = " " * max(1, 10 - len(t_s))
            sp2 = " " * max(1, 21 - len(t_s) - len(sp1) - len(tp_s) - len(d_s))
            l1.text = t_s + sp1 + tp_s + sp2 + d_s
            
            curr, nxt = None, None
            now_m = n.tm_hour * 60 + n.tm_min
            for t in get_today_tasks():
                if t['start_m'] <= now_m < t['end_m']: curr = t
                elif t['start_m'] > now_m and nxt is None: nxt = t
            task_obj = curr if curr else nxt
            
            if task_obj:
                l2.text = f"{n.tm_mday:02d}/{n.tm_mon:02d}/26|{task_obj['s']}-{task_obj['e']}"
                t_name = task_obj['n']
                max_scroll = max(0, len(t_name) - 21)
                gs.main_scroll_idx = min(gs.main_scroll_idx, max_scroll)
                l3.text = t_name[gs.main_scroll_idx : gs.main_scroll_idx + 21]
            else:
                l2.text = f"{n.tm_mday:02d}/{n.tm_mon:02d}/{n.tm_year}"
                l3.text = "--- Free Time ---"

        elif gs.screen == 1: 
            now_m = n.tm_hour * 60 + n.tm_min
            upc =[t for t in get_today_tasks() if t['end_m'] > now_m]
            l1.text = f"AGENDA ({len(upc)} Tasks)"
            if not upc: l2.text = "All tasks done!"; l3.text = ""
            else:
                gs.agenda_idx = min(gs.agenda_idx, len(upc) - 1)
                t_obj = upc[gs.agenda_idx]
                l2.text = f"[{t_obj['s']}-{t_obj['e']}]"
                n_str = t_obj['n']
                l3.text = n_str[:21]
                if len(n_str) > 21: l2.text = n_str[21:42] 
            
        elif gs.screen == 2: 
            mode = "WORK" if gs.pomo_state in[0,1] else "BREAK"
            st = "RUN" if gs.pomo_state in[1,3] else "PAUSE"
            m = int(gs.pomo_remain_s // 60); s = int(gs.pomo_remain_s % 60)
            l1.text = f"POMO {mode} [{st}]"
            l2.text = f"Time:  {m:02d}:{s:02d}"
            l3.text = f"B2/3:{'+/-5m' if st=='PAUSE' else 'Skp'} B1L:P/P"
            
        elif gs.screen == 3: 
            st = "RUN" if gs.sw_running else "PAUSE"
            h = gs.sw_elapsed_s // 3600; m = (gs.sw_elapsed_s % 3600) // 60; s = gs.sw_elapsed_s % 60
            l1.text = f"STOPWATCH[{st}]"
            l2.text = f"   {h:02d}:{m:02d}:{s:02d}"
            l3.text = "B2/3: P/P | Lng: Rst"

        elif gs.screen == 4: 
            l1.text = f"Wi:{gs.ap_ssid} [{'ON' if gs.hotspot_on else 'OFF'}]"
            l2.text = f"Pw:{gs.ap_pass}"
            l3.text = f"IP:{wifi.radio.ipv4_address_ap if gs.hotspot_on else '---'}"

        await asyncio.sleep(0.2)

async def server_poll():
    while True:
        if gs.hotspot_on: server.poll()
        await asyncio.sleep(0.05)

async def main():
    try: server.start(str(wifi.radio.ipv4_address_ap), port=80)
    except: pass
    await asyncio.gather(hardware_inputs(), timing_loops(), refresh_display(), server_poll(), captive_dns())

asyncio.run(main())