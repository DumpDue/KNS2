#!/usr/bin/env python3
"""
KNS Мониторинг — ФИНАЛЬНАЯ ВЕРСИЯ с правильными пинами
Кнопка: GPIO0 (пин 13)
Реле: GPIO1 (пин 11)
"""

import os
import sys
import time
import requests
import gc
import threading
import tkinter as tk
import tkinter.messagebox as messagebox
from datetime import datetime

# ----------------- Настройки -----------------
TEST_MODE = sys.platform.startswith("win")
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.txt")

POLL_INTERVAL = 10           # опрос параметров (сек)
RECONNECT_INTERVAL = 15      # пауза при неудаче (сек)
AUTOSTART_DELAY_MS = 10000   # автозапуск (мс)
RELAY_OFF_TIME = 600         # реле OFF на 10 минут (сек)
BASE_W, BASE_H = 1366, 768  # базовое разрешение для масштабирования
GRAPH_HOURS = 2              # история графика в часах
GRAPH_POINTS = max(10, GRAPH_HOURS * 3600 // POLL_INTERVAL)  # минимум 10 точек

PARAM_CODES = [
    "ob_AvGen", "ob_AvLvl_Max", "av_Lvl",
    "ob_Pump_M_1", "ob_Pump_M_2",
    "ib_Lvl_1", "ib_Lvl_2", "ib_Lvl_3", "ib_Lvl_4",
    "net_code_P1", "net_code_P2", "net_code_Lvl",
    "net_code_Sys", "Av_P1", "Av_P2",
]

# Включение сборщика мусора
gc.enable()

# ----------------- GPIO для OrangePi PB-SBC01-H3 -----------------
# ----------------- GPIO для OrangePi PB-SBC01-H3 -----------------
RELAY_ALARM = None
BUTTON_RESET = None
GPIO_AVAILABLE = False

# ИСПРАВЛЕННЫЕ ПИНЫ (определено тестированием)
RELAY_GPIO = 1    # Реле на GPIO1 (физический пин 11)
BUTTON_GPIO = 0   # Кнопка на GPIO0 (физический пин 13)

if TEST_MODE:
    print("[РЕЖИМ] Эмуляция GPIO (Windows)")
    class Dummy:
        def on(self): print("[GPIO] РЕЛЕ ВКЛ")
        def off(self): print("[GPIO] РЕЛЕ ВЫКЛ")
        def when_pressed(self, f): return
    RELAY_ALARM = Dummy()
    BUTTON_RESET = Dummy()
else:
    try:
        # Пробуем OrangePi.GPIO
        import OPi.GPIO as GPIO
        GPIO.setmode(GPIO.SUNXI)
        GPIO.setwarnings(False)
        
        GPIO.setup(RELAY_GPIO, GPIO.OUT)
        # ИСПРАВЛЕНИЕ: для кнопки NO с подключением к GND используем PULL_UP
        GPIO.setup(BUTTON_GPIO, GPIO.IN, pull_up_down=GPIO.PUD_UP)
        
        class OrangeRelay:
            def on(self): 
                GPIO.output(RELAY_GPIO, GPIO.HIGH)
                print(f"[OrangePi] РЕЛЕ ВКЛ (GPIO{RELAY_GPIO}, пин 11)")
            def off(self): 
                GPIO.output(RELAY_GPIO, GPIO.LOW)
                print(f"[OrangePi] РЕЛЕ ВЫКЛ (GPIO{RELAY_GPIO}, пин 11)")
        
        class OrangeButton:
            def __init__(self):
                self.callback = None
                self._running = True
                self._thread = threading.Thread(target=self._monitor_loop, daemon=True)
                self._thread.start()
            
            def when_pressed(self, callback):
                self.callback = callback
            
            def _monitor_loop(self):
                last = None
                while self._running:
                    try:
                        cur = GPIO.input(BUTTON_GPIO)
                        # ИСПРАВЛЕНИЕ: для кнопки NO с подключением к GND
                        # Нормально: 1 (через pull-up)
                        # При нажатии: 0 (замыкается на GND)
                        if last is not None and last == 0 and cur == 1 and self.callback:
                            print(f"[OrangePi] Кнопка НАЖАТА (GPIO{BUTTON_GPIO}, пин 13)")
                            self.callback()
                        last = cur
                    except Exception as ex:
                        print(f"Ошибка чтения кнопки: {ex}")
                    time.sleep(0.05)
            
            def stop(self):
                self._running = False
        
        RELAY_ALARM = OrangeRelay()
        BUTTON_RESET = OrangeButton()
        GPIO_AVAILABLE = True
        print(f"[УСПЕХ] OrangePi.GPIO инициализирован")
        print(f"  Реле: GPIO{RELAY_GPIO} (пин 11)")
        print(f"  Кнопка: GPIO{BUTTON_GPIO} (пин 13, NO к GND)")
        
    except Exception as e:
        print(f"[ОШИБКА] OrangePi.GPIO: {e}")
        # Используем SYSFS метод
        try:
            print("Используем SYSFS GPIO...")
            
            class SysFSRelay:
                def __init__(self, gpio_num=1):
                    self.gpio_num = gpio_num
                    try:
                        with open('/sys/class/gpio/export', 'w') as f:
                            f.write(str(self.gpio_num))
                        time.sleep(0.1)
                    except:
                        pass  # Уже экспортирован
                    
                    try:
                        with open(f'/sys/class/gpio/gpio{self.gpio_num}/direction', 'w') as f:
                            f.write('out')
                    except Exception as e:
                        print(f"Ошибка настройки направления GPIO {self.gpio_num}: {e}")
                    
                    self.off()
                
                def on(self):
                    try:
                        with open(f'/sys/class/gpio/gpio{self.gpio_num}/value', 'w') as f:
                            f.write('1')
                        print(f"[SYSFS] РЕЛЕ ВКЛ (GPIO{self.gpio_num}, пин 11)")
                    except Exception as e:
                        print(f"Ошибка включения реле: {e}")
                
                def off(self):
                    try:
                        with open(f'/sys/class/gpio/gpio{self.gpio_num}/value', 'w') as f:
                            f.write('0')
                        print(f"[SYSFS] РЕЛЕ ВЫКЛ (GPIO{self.gpio_num}, пин 11)")
                    except Exception as e:
                        print(f"Ошибка выключения реле: {e}")
            
            class SysFSButton:
                def __init__(self, gpio_num=0):
                    self.gpio_num = gpio_num
                    self.callback = None
                    self._running = True
                    
                    try:
                        with open('/sys/class/gpio/export', 'w') as f:
                            f.write(str(self.gpio_num))
                        time.sleep(0.1)
                    except:
                        pass  # Уже экспортирован
                    
                    try:
                        # ИСПРАВЛЕНИЕ: для SYSFS нужно вручную настроить pull-up
                        with open(f'/sys/class/gpio/gpio{self.gpio_num}/direction', 'w') as f:
                            f.write('in')
                        # Включаем pull-up (для некоторых систем может не работать)
                        try:
                            with open(f'/sys/class/gpio/gpio{self.gpio_num}/pull', 'w') as f:
                                f.write('up')
                        except:
                            print("  Pull-up через SYSFS не поддерживается")
                    except Exception as e:
                        print(f"Ошибка настройки направления GPIO {self.gpio_num}: {e}")
                    
                    self._thread = threading.Thread(target=self._monitor_loop, daemon=True)
                    self._thread.start()
                
                def when_pressed(self, callback):
                    self.callback = callback
                
                def _monitor_loop(self):
                    last = None
                    while self._running:
                        try:
                            with open(f'/sys/class/gpio/gpio{self.gpio_num}/value', 'r') as f:
                                cur = int(f.read().strip())
                            # ИСПРАВЛЕНИЕ: для кнопки NO с подключением к GND
                            # Нормально: 1 (через pull-up)
                            # При нажатии: 0 (замыкается на GND)
                            if last is not None and last == 0 and cur == 1 and self.callback:
                                print(f"[SYSFS] Кнопка НАЖАТА (GPIO{self.gpio_num}, пин 13)")
                                self.callback()
                            last = cur
                        except Exception as ex:
                            print(f"Ошибка чтения кнопки: {ex}")
                        time.sleep(0.05)
                
                def stop(self):
                    self._running = False
            
            RELAY_ALARM = SysFSRelay(RELAY_GPIO)
            BUTTON_RESET = SysFSButton(BUTTON_GPIO)
            GPIO_AVAILABLE = True
            print("[УСПЕХ] GPIO через SYSFS")
            print(f"  Реле: GPIO{RELAY_GPIO} (пин 11)")
            print(f"  Кнопка: GPIO{BUTTON_GPIO} (пин 13, NO к GND)")
            
        except Exception as e3:
            print(f"[ОШИБКА] SYSFS GPIO: {e3}")
            class Dummy:
                def on(self): print("[EMU] РЕЛЕ ВКЛ")
                def off(self): print("[EMU] РЕЛЕ ВЫКЛ")
                def when_pressed(self, f): return
            RELAY_ALARM = Dummy()
            BUTTON_RESET = Dummy()

# ----------------- Конфиг -----------------
def load_config():
    if not os.path.exists(CONFIG_FILE):
        return {}
    cfg = {}
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            for line in f:
                if "=" in line and not line.strip().startswith("#"):
                    k, v = line.strip().split("=", 1)
                    cfg[k] = v
    except Exception as e:
        print("Ошибка чтения конфига:", e)
    return cfg

def save_config(d):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            for k, v in d.items():
                f.write(f"{k}={v}\n")
    except Exception as e:
        print("Ошибка сохранения конфига:", e)

# ----------------- OwenCloud API -----------------
def get_token(cfg):
    if not cfg or "USERNAME" not in cfg or "PASSWORD" not in cfg:
        return None
    try:
        r = requests.post("https://api.owencloud.ru/v1/auth/open",
                          json={"login": cfg["USERNAME"], "password": cfg["PASSWORD"]},
                          timeout=10)
        if r.status_code == 200:
            return r.json().get("token")
    except Exception as e:
        print("Ошибка авторизации:", e)
    return None

def get_device_info(token, device_id):
    try:
        r = requests.post(f"https://api.owencloud.ru/v1/device/{device_id}",
                          headers={"Authorization": f"Bearer {token}"},
                          json={}, timeout=10)
        if r.status_code == 200:
            return r.json()
    except Exception as e:
        print("Ошибка устройства:", e)
    return None

def get_parameter_values(token, param_ids):
    if not param_ids:
        return {}
    try:
        r = requests.post("https://api.owencloud.ru/v1/parameters/last-data",
                          headers={"Authorization": f"Bearer {token}"},
                          json={"ids": list(param_ids.values())},
                          timeout=10)
        if r.status_code != 200:
            return {}
        raw = r.json()
        data = raw.get("result", []) if isinstance(raw, dict) else raw
        vals = {}
        for item in data:
            if not isinstance(item, dict):
                continue
            pid = item.get("id")
            values = item.get("values", [])
            v = values[-1].get("v", 0) if values else 0
            code = next((k for k, i in param_ids.items() if i == pid), None)
            if code:
                try:
                    vals[code] = int(float(v))
                except:
                    vals[code] = 1 if str(v).lower() in ["true", "1", "on", "авария", "alarm"] else 0
        return vals
    except Exception as e:
        print("Ошибка параметров:", e)
        return {}

# ----------------- График (оптимизированный) -----------------
class OptimizedGraph:
    def __init__(self, canvas, x=0, y=0, w=None, h=None, max_points=GRAPH_POINTS, color="#00ccff"):
        self.canvas = canvas
        self.x = x
        self.y = y
        self.w = int(canvas["width"]) if w is None else w
        self.h = int(canvas["height"]) if h is None else h
        self.max_points = max_points
        self.color = color
        self.buffer = []
        self.poly_id = None
        self.time_elements = []

        self.bg_rect = self.canvas.create_rectangle(
            self.x, self.y, self.x + self.w, self.y + self.h,
            fill="#111", outline="#333", width=2
        )
        self._draw_static_grid()

    def _draw_static_grid(self):
        levels = [0.0, 0.25, 0.5, 0.75, 1.0]
        labels = ["НИЖЕ УР1", "ВЫШЕ УР1", "ВЫШЕ УР2", "ВЫШЕ УР3", "ПЕРЕЛИВ"]
        for i, (level, label) in enumerate(zip(levels, labels)):
            y = self.y + self.h - (level * self.h)
            self.canvas.create_line(
                self.x, y, self.x + self.w, y,
                fill="#333", dash=(2, 2), tags="static_grid"
            )
            self.canvas.create_text(
                self.x - 8, y, text=label,
                fill="#666", anchor="e", font=("Arial", 9), tags="static_grid"
            )

    def push(self, val, timestamp=None):
        if timestamp is None:
            timestamp = time.time()

        try:
            v = float(val)
        except:
            v = 0.0
        v = max(0.0, min(1.0, v))
        self.buffer.append((timestamp, v))

        if len(self.buffer) > self.max_points:
            self.buffer.pop(0)

        self._redraw_graph()

    def _redraw_graph(self):
        if self.poly_id:
            try:
                self.canvas.delete(self.poly_id)
            except:
                pass
            self.poly_id = None

        for element in self.time_elements:
            try:
                self.canvas.delete(element)
            except:
                pass
        self.time_elements = []

        if not self.buffer:
            return

        self._draw_time_scale()

        count = len(self.buffer)
        step = self.w / max(1, count - 1)

        coords = []
        for i, (ts, v) in enumerate(self.buffer):
            px = self.x + i * step
            py = self.y + self.h - (v * self.h)
            coords.extend([px, py])

        if len(coords) >= 4:
            self.poly_id = self.canvas.create_line(
                *coords,
                fill=self.color,
                width=3,
                smooth=True,
                tags="graph_line"
            )

    def _draw_time_scale(self):
        if len(self.buffer) < 2:
            return

        start_time = self.buffer[0][0]
        end_time = self.buffer[-1][0]
        time_range = max(1, end_time - start_time)

        interval = 30 * 60
        current_time = ((int(start_time) // interval) + 1) * interval

        while current_time <= end_time:
            x_pos = self.x + ((current_time - start_time) / time_range) * self.w

            if self.x <= x_pos <= self.x + self.w:
                line_id = self.canvas.create_line(
                    x_pos, self.y, x_pos, self.y + self.h,
                    fill="#333", dash=(1, 2), tags="time_marker"
                )
                self.time_elements.append(line_id)

                time_str = datetime.fromtimestamp(current_time).strftime("%H:%M")
                text_id = self.canvas.create_text(
                    x_pos, self.y + self.h + 15,
                    text=time_str, fill="#888",
                    font=("Arial", 9), anchor="n", tags="time_label"
                )
                self.time_elements.append(text_id)

            current_time += interval

# ----------------- Визуализация емкости -----------------
class TankVisualization:
    def __init__(self, canvas, x=0, y=0, width=120, height=200):
        self.canvas = canvas
        self.x = x
        self.y = y
        self.width = width
        self.height = height
        self.level_height = 0
        self.water_color = "#00ccff"
        self.tank_color = "#333333"
        self._create_tank_elements()

    def _create_tank_elements(self):
        self.tank_bg = self.canvas.create_rectangle(
            self.x, self.y,
            self.x + self.width,
            self.y + self.height,
            fill="#111111", outline=self.tank_color, width=3
        )

        self.level_marks = []
        level_positions = [0.05, 0.30, 0.70, 0.85, 0.95]
        level_labels = ["0", "1", "2", "3", "П"]

        for i, (pos, label) in enumerate(zip(level_positions, level_labels)):
            y_pos = self.y + self.height - (pos * self.height)
            mark = self.canvas.create_line(
                self.x, y_pos, self.x + self.width, y_pos,
                fill="#666666", dash=(2, 2), width=1, tags=("lvl_line",)
            )
            self.level_marks.append(mark)

            label_text = self.canvas.create_text(
                self.x + self.width + 5, y_pos,
                text=f"{label})", fill="#888888", font=("Arial", 12),
                anchor="w", tags=("lvl_label",)
            )
            self.level_marks.append(label_text)

        self.water_fill = self.canvas.create_rectangle(
            self.x, self.y + self.height,
            self.x + self.width, self.y + self.height,
            fill=self.water_color, outline=""
        )

        self.canvas.create_line(
            self.x, self.y, self.x + self.width, self.y,
            fill=self.tank_color, width=3
        )

    def update_level(self, level_code, sensor_states):
        level_map = {
            "НИЖЕ 1УР": 0.15,
            "ВЫШЕ 1УР": 0.45,
            "ВЫШЕ 2УР": 0.70,
            "ВЫШЕ 3УР": 0.85,
            "ПЕРЕЛИВ": 0.95
        }

        base_level = level_map.get(level_code, 0.05)

        if sensor_states.get("ib_Lvl_1") == 1:
            base_level = max(base_level, 0.30)
        if sensor_states.get("ib_Lvl_2") == 1:
            base_level = max(base_level, 0.70)
        if sensor_states.get("ib_Lvl_3") == 1:
            base_level = max(base_level, 0.95)
        if sensor_states.get("ib_Lvl_4") == 1:
            base_level = max(base_level, 0.98)

        water_top = self.y + self.height - (base_level * self.height)
        water_bottom = self.y + self.height

        current_coords = self.canvas.coords(self.water_fill)
        if current_coords and len(current_coords) >= 4:
            current_top = current_coords[1]
            new_top = current_top + (water_top - current_top) * 0.3
        else:
            new_top = water_top

        self.canvas.coords(
            self.water_fill,
            self.x, new_top,
            self.x + self.width, water_bottom
        )

        self._highlight_active_sensors(sensor_states)

    def _highlight_active_sensors(self, sensor_states):
        sensor_colors = {
            "ib_Lvl_1": "#00ff00",
            "ib_Lvl_2": "#ffff00",
            "ib_Lvl_3": "#ffaa00",
            "ib_Lvl_4": "#ff0000"
        }

        sensor_positions = {
            "ib_Lvl_1": 0.05,
            "ib_Lvl_2": 0.30,
            "ib_Lvl_3": 0.70,
            "ib_Lvl_4": 0.95
        }

        for item in self.level_marks:
            try:
                if self.canvas.type(item) == 'line':
                    self.canvas.itemconfig(item, fill="#666666", width=1)
            except Exception:
                pass

        for sensor, state in sensor_states.items():
            if sensor in sensor_positions and state == 1:
                y_pos = self.y + self.height - (sensor_positions[sensor] * self.height)
                for mark in self.level_marks:
                    try:
                        if self.canvas.type(mark) == 'line':
                            coords = self.canvas.coords(mark)
                            if coords and abs(coords[1] - y_pos) < 3:
                                self.canvas.itemconfig(
                                    mark,
                                    fill=sensor_colors.get(sensor, "#ff4444"),
                                    width=3
                                )
                                break
                    except Exception:
                        continue

# ----------------- GUI (оптимизированный) -----------------
class ConfigEditor(tk.Toplevel):
    def __init__(self, master, cfg, scale):
        super().__init__(master)
        self.title("Настройки OwenCloud")
        self.configure(bg="#1a1a1a")
        w = int(600 * scale); h = int(350 * scale)
        self.geometry(f"{w}x{h}")
        self.resizable(False, False)
        self.result = None
        font = ("Arial", int(12 * scale))

        tk.Label(self, text="Настройки подключения OwenCloud",
                 bg="#1a1a1a", fg="white", font=font, pady=10).pack()

        frm = tk.Frame(self, bg="#1a1a1a")
        frm.pack(fill="both", expand=True, padx=20)

        fields = [("Пользователь", "USERNAME", False),
                 ("Пароль", "PASSWORD", True),
                 ("ID устройства", "DEVICE_ID", False)]

        self.entries = {}
        for label, name, pw in fields:
            tk.Label(frm, text=label, bg="#1a1a1a", fg="white",
                    anchor="w", font=font).pack(fill="x", pady=(8, 0))
            e = tk.Entry(frm, font=font, show="*" if pw else "", bg="#333", fg="white")
            e.pack(fill="x", pady=4)
            self.entries[name] = e

        if cfg:
            for k, e in self.entries.items():
                if k in cfg:
                    e.insert(0, cfg[k])

        btn_frame = tk.Frame(self, bg="#1a1a1a")
        btn_frame.pack(pady=15)

        tk.Button(btn_frame, text="Сохранить", bg="#2aa888", fg="black",
                 font=font, command=self.on_save, width=12).pack(side="left", padx=10)
        tk.Button(btn_frame, text="Отмена", bg="#a33", fg="white",
                 font=font, command=self.destroy, width=12).pack(side="left", padx=10)

        self.bind("<Return>", lambda ev: self.on_save())
        self.bind("<Escape>", lambda ev: self.destroy())
        self.after(100, lambda: list(self.entries.values())[0].focus_set())

    def on_save(self):
        data = {k: e.get().strip() for k, e in self.entries.items()}
        if not all(data.values()):
            messagebox.showwarning("Внимание", "Заполните все поля")
            return
        save_config(data)
        self.result = data
        self.destroy()

class KNS_GUI:
    def __init__(self, root, scale):
        self.root = root
        self.scale = scale
        self.root.title("Мониторинг КНС")
        self.root.configure(bg="#0a0a0a")
        self.root.attributes("-fullscreen", True)
        self.fullscreen = True

        self.font_title = ("Arial", int(28 * scale), "bold")
        self.font_header = ("Arial", int(16 * scale), "bold")
        self.font_normal = ("Arial", int(14 * scale))
        self.font_small = ("Arial", int(10 * scale))

        self.main = tk.Frame(root, bg="#0a0a0a")
        self.main.pack(expand=True, fill="both", padx=20, pady=10)

        title_frame = tk.Frame(self.main, bg="#0a0a0a")
        title_frame.pack(fill="x", pady=(0, 10))

        self.lbl_title = tk.Label(title_frame, text=">>> СИСТЕМА МОНИТОРИНГА КНС <<<",
                                 font=self.font_title, fg="#00ccff", bg="#0a0a0a")
        self.lbl_title.pack()

        content_frame = tk.Frame(self.main, bg="#0a0a0a")
        content_frame.pack(expand=True, fill="both")

        left_frame = tk.Frame(content_frame, bg="#0a0a0a")
        left_frame.pack(side="left", fill="both", expand=True, padx=(0, 20))

        status_card = tk.Frame(left_frame, bg="#1a1a1a", relief="raised", bd=1)
        status_card.pack(fill="x", pady=(0, 15))

        tk.Label(status_card, text="[СТАТУС СИСТЕМЫ]", font=self.font_header,
                fg="#00ccff", bg="#1a1a1a").pack(pady=(10, 5))
        self.lbl_status = tk.Label(status_card, text="---", font=self.font_normal,
                                  fg="lime", bg="#1a1a1a")
        self.lbl_status.pack(pady=(0, 10))

        pumps_card = tk.Frame(left_frame, bg="#1a1a1a", relief="raised", bd=1)
        pumps_card.pack(fill="x", pady=(0, 15))

        tk.Label(pumps_card, text="[СОСТОЯНИЕ НАСОСОВ]", font=self.font_header,
                fg="#00ccff", bg="#1a1a1a").pack(pady=(10, 8))
        self.lbl_pumps = tk.Label(pumps_card, text="Насос 1: ---\nНасос 2: ---",
                                 font=self.font_normal, fg="white", bg="#1a1a1a",
                                 justify="left")
        self.lbl_pumps.pack(pady=(0, 10))

        tank_card = tk.Frame(left_frame, bg="#1a1a1a", relief="raised", bd=1)
        tank_card.pack(fill="x", pady=(0, 15))

        tk.Label(tank_card, text="[УРОВЕНЬ В ЕМКОСТИ]", font=self.font_header,
                fg="#00ccff", bg="#1a1a1a").pack(pady=(10, 8))

        tank_canvas = tk.Canvas(tank_card, width=270, height=320, bg="#1a1a1a", highlightthickness=0)
        tank_canvas.pack(pady=(0, 10))
        self.tank_viz = TankVisualization(tank_canvas, 15, 10, 220, 300)

        right_frame = tk.Frame(content_frame, bg="#0a0a0a")
        right_frame.pack(side="right", fill="both", expand=True)

        graph_card = tk.Frame(right_frame, bg="#1a1a1a", relief="raised", bd=1)
        graph_card.pack(fill="both", expand=True, pady=(0, 15))

        tk.Label(graph_card, text="[ГРАФИК УРОВНЯ]", font=self.font_header,
                fg="#00ccff", bg="#1a1a1a").pack(pady=(10, 8))

        canvas_w = int(850 * scale)
        canvas_h = int(400 * scale)
        self.canvas = tk.Canvas(graph_card, width=canvas_w, height=canvas_h,
                               bg="#111", highlightthickness=0)
        self.canvas.pack(pady=(0, 10), padx=10)
        self.graph = OptimizedGraph(self.canvas, 80, 10, canvas_w-110, canvas_h-100)

        alarms_card = tk.Frame(right_frame, bg="#1a1a1a", relief="raised", bd=1)
        alarms_card.pack(fill="x")

        tk.Label(alarms_card, text="[АВАРИЙНЫЕ СИГНАЛЫ]", font=self.font_header,
                fg="#ff4444", bg="#1a1a1a").pack(pady=(10, 8))
        self.lbl_alarms = tk.Label(alarms_card, text="Нет аварий",
                                  font=self.font_normal, fg="lime", bg="#1a1a1a")
        self.lbl_alarms.pack(pady=(0, 10))

        footer_frame = tk.Frame(self.main, bg="#0a0a0a")
        footer_frame.pack(fill="x", pady=(15, 5))

        sys_frame = tk.Frame(footer_frame, bg="#0a0a0a")
        sys_frame.pack(fill="x", pady=5)

        self.lbl_sys = tk.Label(sys_frame, text="CPU: ---% RAM: ---% | Переподключений: 0",
                               font=self.font_small, fg="#888", bg="#0a0a0a")
        self.lbl_sys.pack()

        self.lbl_connection = tk.Label(footer_frame, text="Связь: ---",
                                      font=self.font_small, fg="gray", bg="#0a0a0a")
        self.lbl_connection.pack()

        self.lbl_hint = tk.Label(footer_frame,
                                text="Пробел/Кнопка - реле OFF 10 мин | Enter - настройки | Esc - выход",
                                font=self.font_small, fg="#555", bg="#0a0a0a")
        self.lbl_hint.pack(pady=(5, 0))

        self.current_level_frac = 0.0
        self.target_level_frac = 0.0

    def toggle_fullscreen(self):
        self.fullscreen = not self.fullscreen
        self.root.attributes("-fullscreen", self.fullscreen)

    def update_all(self, server_vals, derived):
        system_str = derived.get("system_str", "---")
        self.lbl_status.configure(text=system_str)

        pump1 = derived.get("pump1_str", "---")
        pump2 = derived.get("pump2_str", "---")
        self.lbl_pumps.configure(text=f"Насос 1: {pump1}\nНасос 2: {pump2}")

        alarms = derived.get("alarms_list", [])
        if alarms:
            self.lbl_alarms.configure(text="[!] " + "\n[!] ".join(alarms), fg="#ff4444")
        else:
            self.lbl_alarms.configure(text="Нет аварий", fg="lime")

        cpu = 0; ram = 0
        reconnects = derived.get("reconnects", 0)
        self.lbl_sys.configure(text=f"CPU: {cpu:.0f}% | RAM: {ram:.0f}% | Переподкл: {reconnects}")

        conn_ok = derived.get("conn_ok", False)
        last_update = derived.get("last_update", "---")
        conn_text = "Связь есть" if conn_ok else "Нет связи"
        self.lbl_connection.configure(text=f"{conn_text} | {last_update}")

        level_code = derived.get("level_code_text", "НИЖЕ 1УР")
        self.tank_viz.update_level(level_code, server_vals)

        code_map = {"НИЖЕ 1УР": 0.05, "ВЫШЕ 1УР": 0.25, "ВЫШЕ 2УР": 0.50,
                   "ВЫШЕ 3УР": 0.75, "ПЕРЕЛИВ": 0.98}
        frac = code_map.get(level_code, 0.0)
        self.target_level_frac = frac
        self.graph.push(frac, time.time())

    def anim_tick(self):
        self.current_level_frac += (self.target_level_frac - self.current_level_frac) * 0.15
        self.root.after(200, self.anim_tick)

# ----------------- Главный контроллер -----------------
class Controller:
    def __init__(self, root, scale):
        self.root = root
        self.scale = scale
        self.cfg = load_config()
        self.token = None
        self.param_ids = {}
        self.gui = KNS_GUI(root, scale)

        self.root.bind("<space>", self.space_pressed)
        self.root.bind("<Return>", self.enter_pressed)
        self.root.bind("<Escape>", self.esc_pressed)
        self.root.bind("<Key>", self.any_key_detected)

        try:
            BUTTON_RESET.when_pressed(self.space_pressed)
            print("[УСПЕХ] Физическая кнопка инициализирована")
        except Exception as e:
            print(f"[ОШИБКА] Кнопка: {e}")

        self.reconnects = 0
        self.start_ts = time.time()
        self.last_update_ts = None
        self.relay_off_until = None
        self.user_pressed_key = False
        self.autostart_job = None
        self.monitor_job = None

        self.root.after(200, self.gui.anim_tick)
        self.gui.lbl_connection.configure(text="Загрузка... Нажмите любую клавишу для настроек")
        self.autostart_job = self.root.after(AUTOSTART_DELAY_MS, self.autostart_check)

        self.root.after(30000, self._memory_cleanup)

    def _memory_cleanup(self):
        gc.collect()
        self.root.after(30000, self._memory_cleanup)

    def any_key_detected(self, ev=None):
        self.user_pressed_key = True

    def enter_pressed(self, ev=None):
        self.open_config_editor()

    def esc_pressed(self, ev=None):
        if self.gui.fullscreen:
            self.gui.toggle_fullscreen()
            self.gui.lbl_connection.configure(text="Полноэкранный режим выключен - Esc для выхода")
            self.root.after(4000, lambda: self.gui.lbl_connection.configure(text=""))
        else:
            self.exit_program()

    def space_pressed(self, ev=None):
        print("[КНОПКА] Сброс - реле OFF на 10 минут")
        try:
            RELAY_ALARM.off()
        except Exception:
            pass
        self.relay_off_until = time.time() + RELAY_OFF_TIME
        self.gui.lbl_connection.configure(
            text=f"Реле выключено до {datetime.fromtimestamp(self.relay_off_until).strftime('%H:%M:%S')}"
        )
        self.root.after(5000, lambda: self.gui.lbl_connection.configure(text=""))

    def open_config_editor(self):
        editor = ConfigEditor(self.root, self.cfg or {}, self.scale)
        self.root.wait_window(editor)
        if editor.result:
            self.cfg = editor.result
            self.token = None
            self.param_ids = {}
            self.reconnects = 0
            self.gui.lbl_connection.configure(text="Конфигурация сохранена")
            self.root.after(1000, lambda: self.gui.lbl_connection.configure(text=""))
            if self.monitor_job:
                try:
                    self.root.after_cancel(self.monitor_job)
                except Exception:
                    pass
            self.monitor_job = self.root.after(100, self.monitor_tick)

    def autostart_check(self):
        if self.user_pressed_key:
            self.open_config_editor()
        else:
            self.monitor_job = self.root.after(10, self.monitor_tick)

    def exit_program(self):
        try:
            RELAY_ALARM.off()
        except:
            pass
        print("Выход")
        self.root.quit()
        sys.exit(0)

    def monitor_tick(self):
        if self.monitor_job:
            try:
                self.root.after_cancel(self.monitor_job)
            except Exception:
                pass

        uptime = self._fmt_uptime(time.time() - self.start_ts)

        # Управление реле
        if self.relay_off_until and time.time() < self.relay_off_until:
            try:
                RELAY_ALARM.off()
            except Exception:
                pass
        else:
            self.relay_off_until = None

        # Проверка конфигурации
        if not self.cfg or not all(k in self.cfg for k in ["USERNAME", "PASSWORD", "DEVICE_ID"]):
            self.gui.update_all({}, {
                "system_str": "Требуется настройка",
                "reconnects": self.reconnects,
                "conn_ok": False,
                "last_update": "---"
            })
            self.monitor_job = self.root.after(RECONNECT_INTERVAL * 1000, self.monitor_tick)
            return

        # Получение токена
        if not self.token:
            self.token = get_token(self.cfg)
            if not self.token:
                self.reconnects += 1
                self.gui.update_all({}, {
                    "system_str": "Ошибка авторизации",
                    "reconnects": self.reconnects,
                    "conn_ok": False,
                    "last_update": "---"
                })
                self.monitor_job = self.root.after(RECONNECT_INTERVAL * 1000, self.monitor_tick)
                return

        # Получение ID параметров
        if not self.param_ids:
            try:
                info = get_device_info(self.token, int(self.cfg["DEVICE_ID"]))
            except Exception:
                info = None
            if not info:
                self.token = None
                self.reconnects += 1
                self.gui.update_all({}, {
                    "system_str": "Ошибка устройства",
                    "reconnects": self.reconnects,
                    "conn_ok": False,
                    "last_update": "---"
                })
                self.monitor_job = self.root.after(RECONNECT_INTERVAL * 1000, self.monitor_tick)
                return

            params = info.get("parameters") or info.get("data") or []
            self.param_ids = {}
            for p in params:
                code = p.get("code")
                pid = p.get("id")
                if code and pid and code in PARAM_CODES:
                    self.param_ids[code] = pid

        # Получение значений
        vals = get_parameter_values(self.token, self.param_ids)
        if not vals:
            self.token = None
            self.reconnects += 1
            #try:
		#RELAY_ALARM.on()
            #except Exception:
                #pass
            self.gui.update_all({}, {
                "system_str": "Нет связи с облаком",
                "reconnects": self.reconnects,
                "conn_ok": False,
                "last_update": "---"
            })
            self.monitor_job = self.root.after(RECONNECT_INTERVAL * 1000, self.monitor_tick)
            return

        # Обработка значений
        sys_map = {0: "[СТОП]", 1: "[ТЕСТ]", 2: "[РАБОТА]", 3: "[АВАРИЯ]"}
        pump_map = {0: "[ОТКЛ]", 1: "[ВЫКЛ]", 2: "[ВКЛ]", 3: "[АВАРИЯ]", 4:"[РЕЗЕРВ]"}
        lvl_map = {0: "НИЖЕ 1УР", 1: "ВЫШЕ 1УР", 2: "ВЫШЕ 2УР",
                  3: "ВЫШЕ 3УР", 4: "ПЕРЕЛИВ"}

        system_str = sys_map.get(vals.get("net_code_Sys", 0), "---")
        pump1_str = pump_map.get(vals.get("net_code_P1", 0), "---")
        pump2_str = pump_map.get(vals.get("net_code_P2", 0), "---")
        level_code_text = lvl_map.get(vals.get("net_code_Lvl", 0), "НИЖЕ 1УР")

        # Аварии
        alarms = []
        if vals.get("ob_AvGen"): alarms.append("Общая авария")
        if vals.get("ob_AvLvl_Max"): alarms.append("Перелив")
        if vals.get("av_Lvl"): alarms.append("Датчики уровня")
        if vals.get("Av_P1"): alarms.append("Насос 1")
        if vals.get("Av_P2"): alarms.append("Насос 2")

        # Управление реле
        if not self.relay_off_until:
            try:
                if alarms:
                    RELAY_ALARM.on()
                else:
                    RELAY_ALARM.off()
            except Exception:
                pass

        self.last_update_ts = time.time()

        # Данные для GUI
        derived = {
            "system_str": system_str,
            "pump1_str": pump1_str,
            "pump2_str": pump2_str,
            "level_code_text": level_code_text,
            "alarms_list": alarms,
            "uptime": uptime,
            "reconnects": self.reconnects,
            "last_update": datetime.fromtimestamp(self.last_update_ts).strftime("%H:%M:%S"),
            "conn_ok": True
        }

        self.gui.update_all(vals, derived)
        self.monitor_job = self.root.after(POLL_INTERVAL * 1000, self.monitor_tick)

    def _fmt_uptime(self, seconds):
        s = int(seconds)
        h = s // 3600
        m = (s % 3600) // 60
        return f"{h}ч {m}м"

# ----------------- Запуск -----------------
def main():
    root = tk.Tk()
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    scale = max(0.5, min(sw / BASE_W, sh / BASE_H) * 0.9)
    ctrl = Controller(root, scale)
    print("[ЗАПУСК] Мониторинг КНС (исправленная версия)")
    root.mainloop()

if __name__ == "__main__":
    main()