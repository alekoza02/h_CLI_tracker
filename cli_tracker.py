import shutil
import math
import bisect
from operator import itemgetter
import time
import argparse
import os

# ----------------------------------------------------------------
# ----------------------------------------------------------------
# ----------------------------------------------------------------

RESET = "[0m"


def rgb(R=5, G=5, B=5):
  '''ANSI 256-color foreground escape from a 0-5 RGB cube.'''
  return f"[38;5;{16 + 36 * R + 6 * G + B}m"

# ----------------------------------------------------------------
# ----------------------------------------------------------------
# ----------------------------------------------------------------

class FileManager:
  def __init__(self, args):
    self.args = args
    self.prev = None
    self.readings = 0
    self.reset()


  def reset(self):
    self.offset = 0       # bytes already consumed (always ends right after a newline)
    self.data = []
    self.metadata = []


  def open_file(self):
    stat = os.stat(self.args.f)
    state = (stat.st_mtime, stat.st_size)

    if state == self.prev:
      return None

    if self.prev is not None and (stat.st_size < self.offset or (stat.st_size == self.prev[1] and stat.st_mtime != self.prev[0])):
      self.reset()    # truncated or rewritten: the cached data can't be trusted

    self.prev = state
    self.readings += 1

    with open(self.args.f, "rb") as f:
      f.seek(self.offset)
      chunk = f.read()

    end = chunk.rfind(b"\n") + 1     # 0 if no complete line yet: wait for the newline
    self.offset += end
    return chunk[:end].decode("utf-8", errors="replace").split("\n")[:-1] if end else []


  def parse_lines(self, lines):
    for line in lines:
      try:
        coordinates = line.split()

        if len(coordinates) == 2:
          self.data.append((float(coordinates[0]), float(coordinates[1])))

        elif len(coordinates) == 3:
          self.data.append((float(coordinates[0]), float(coordinates[1]), float(coordinates[2])))

        else:
          raise ValueError

      except ValueError:
        self.metadata.append(line)


  def load_data_from_file(self):
    lines = self.open_file()
    update_request = lines is not None
    if update_request:
      self.parse_lines(lines)
    return self.data, self.metadata, update_request

# ----------------------------------------------------------------
# ----------------------------------------------------------------
# ----------------------------------------------------------------

class PlotManager:
  
  def __init__(self, parent, color, second_color, round_y, measure_unit_y):
    self.parent = parent
    self.can_plot = False
    self.x_labels = []
    self.y_values = []     # numbers for the 5 y ticks; formatted when drawn
    self.round_y = round_y
    self.measure_unit_y = measure_unit_y
    self.color = color
    self.second_color = second_color
    self.analytics = {
      'len' : None,
      'current_perc' : 0,
      'x_tracked' : None
    }

    self.set_boundaries(0, 0, 10, 10)
    self.set_x_limits()
    self.set_y_limits()
    self.track_last_tail()


  def set_y_limits(self, lower=None, upper=None):
    self.y_lower_limit = lower
    self.y_upper_limit = upper
  
  
  def set_x_limits(self, lower=None, upper=None):
    self.x_lower_limit = lower
    self.x_upper_limit = upper


  def set_plot_data(self, data, metadata="", channels=1):
    if len(data) > 2 and not self.analytics['tracked_type'] is None:
      
      if self.analytics['tracked_type'] == 'elements':
        self.original = data[-self.analytics['x_tracked']:]
  
      elif self.analytics['tracked_type'] == 'seconds':
        x_last = data[-1][0]
        x_first = x_last - self.analytics['x_tracked']
        # binary search (x is assumed to grow with the file): nearest point to x_first, earliest wins ties
        index = bisect.bisect_left(data, x_first, key=lambda coords: coords[0])
        if index > 0 and (index == len(data) or abs(data[index - 1][0] - x_first) <= abs(data[index][0] - x_first)):
          index = bisect.bisect_left(data, data[index - 1][0], 0, index, key=lambda coords: coords[0])   # first of any equal x
        self.original = data[index:]
        self.set_x_limits(max(0, x_first), x_last)
    
    else:
      self.original = data

    self.metadata = metadata
    self.can_plot = True

    self.analytics['len'] = len(data)
    
    if len(self.original) > 1:
      self.normalize_data(channels)
      self.apply_screen_coords(channels)
      self.get_x_labels()
      self.get_y_values()
    else:
      self.can_plot = False
      self.parent.send_error("Insufficent points", self.x + int(self.w / 2), self.y + int(self.h / 2))


  def get_x_labels(self):
    '''The x axis is always time: the unit adapts to the span (s, m s, h m, d h).'''
    delta = self.max_x - self.min_x

    values = [self.min_x + i * delta / 4 for i in range(5)]

    if self.max_x < 60:
      self.x_labels = [f"{values[i]:.1f}s" for i in range(5)]
    elif self.max_x < 3600:
      self.x_labels = [f"{values[i] // 60:.0f}m {values[i] % 60:.0f}s" for i in range(5)]
    elif self.max_x < 3600 * 24:
      self.x_labels = [f"{values[i] // 3600:.0f}h {values[i] % 3600 // 60:.0f}m" for i in range(5)]
    else:
      self.x_labels = [f"{values[i] // (3600 * 24):.0f}d {values[i] % (3600 * 24) // 3600:.0f}h" for i in range(5)]


  def get_y_values(self):
    delta = self.max_y - self.min_y

    values = [self.min_y + i * delta / 4 for i in range(5)]
    self.y_values = values


  def set_boundaries(self, x, y, w, h):
    self.x = x + 8
    self.y = y
    self.w = w - 2
    self.h = h - 2


  def normalize_data(self, channels=1):
    self.normalized_data = []

    # exact extents over every point (C-level passes, so cheap even for huge files)
    y_getters = [itemgetter(i) for i in range(1, 2 * channels, 2)]
    min_x = min(map(itemgetter(0), self.original))
    max_x = max(map(itemgetter(0), self.original))
    min_y = min(min(map(g, self.original)) for g in y_getters)
    max_y = max(max(map(g, self.original)) for g in y_getters)

    self.analytics['current_perc'] = max_y

    if not self.y_lower_limit is None:
      min_y = self.y_lower_limit
    
    if not self.y_upper_limit is None:
      max_y = self.y_upper_limit
    
    if not self.x_lower_limit is None:
      min_x = self.x_lower_limit
    
    if not self.x_upper_limit is None:
      max_x = self.x_upper_limit

    if min_y == max_y:
      min_y -= 1
      max_y += 1
    
    if min_x == max_x:
      min_x -= 1
      max_x += 1
    
    self.max_x, self.min_x, self.max_y, self.min_y = max_x, min_x, max_y, min_y

    delta_x, delta_y = max_x - min_x, max_y - min_y

    for coords in self.downsample(min_x, delta_x, channels):
      fin_coords = [(coords[0] - min_x) / (delta_x)]
      for i in range(1, 2 * channels, 2):
        fin_coords.extend([(coords[i] - min_y) / (delta_y), coords[i + 1]])
      
      self.normalized_data.append(tuple(fin_coords))


  def downsample(self, min_x, delta_x, channels=1):
    '''Points to draw. With more points than the plot can show, keeps the lowest and highest point of
    every channel in each screen column, so the picture stays the same. Column edges are found by
    binary search (x is assumed to grow with the file). `self.original` is left untouched.'''
    steps = int(self.w - 6)    # screen x = self.x + steps * normalized x, rounded to a column
    points = self.original

    if steps < 1 or len(points) <= 4 * (steps + 1) * channels:
      return points

    get_x = itemgetter(0)
    edges = [0]
    for k in range(1, steps + 1):
      edges.append(bisect.bisect_left(points, min_x + delta_x * (k - 0.5) / steps, edges[-1], key=get_x))
    edges.append(len(points))

    kept = []
    for start, end in zip(edges, edges[1:]):
      segment = points[start:end]
      if len(segment) <= 2 * channels:
        kept.extend(segment)
        continue

      chosen = {}
      for i in range(1, 2 * channels, 2):
        for point in (min(segment, key=itemgetter(i)), max(segment, key=itemgetter(i))):
          chosen[id(point)] = point
      kept.extend(sorted(chosen.values(), key=get_x))

    return kept


  def apply_screen_coords(self, channels=1):
    self.screen_data = []

    for coords in self.normalized_data:
      fin_coords = [self.x + (self.w - 6) * coords[0]]
      for i in range(1, 2 * channels, 2):
        fin_coords.extend([self.y + self.h * (1 - coords[i]), coords[i + 1]])
      
      self.screen_data.append(tuple(fin_coords))


  def track_last_tail(self, elements=None, typology=None):
    '''Available modes: `seconds`, `elements`'''
    self.analytics['x_tracked'] = elements
    self.analytics['tracked_type'] = typology

# ----------------------------------------------------------------
# ----------------------------------------------------------------
# ----------------------------------------------------------------

class Terminal:

  char_map = {
    "lu" : "╭",
    "ru" : "╮",
    "ld" : "╰",
    "rd" : "╯",
    "vert" : "│",
    "hori" : "─",
  }

  light_map = ".,-~*=!#@$"

  def __init__(self, args):
    self.args = args
    
    self.w, self.h = 0, 0
    self.w_old, self.h_old = None, None
    
    self.update()
    self.reset_canvas()
    self.frame_number = 0
    self.finished = False
    self.file_manager = FileManager(args)  

    data_plot_settings = {
      "parent" : self,
      "color" : (3, 5, 5),
      "second_color" : (5, 5, 5),
      "round_y" : 0,
      "measure_unit_y" : "%",
    }

    interpol_plot_settings = {
      "parent" : self,
      "color" : (5, 3, 1),
      "second_color" : (5, 5, 2),
      "round_y" : 1,
      "measure_unit_y" : "s",
    }

    self.data_plot = PlotManager(**data_plot_settings)
    self.interpol_data = []
    self.interpol_plot = PlotManager(**interpol_plot_settings)

    self.colored_list = None    # the list `color_plot` last worked on, and how far it got
    self.colored_upto = 0

    self.start_frame_time = 0
    self.partial_frame_time = 1
    self.total_frame_time = 1


  def update(self):
    self.start_frame_time = time.perf_counter()
    self.w_old, self.h_old = self.w, self.h
    self.w, self.h = self.get_size()
    return self.w_old != self.w or self.h_old != self.h


  def get_size(self):
    return shutil.get_terminal_size()


  def reset(self, clear=False):
    if clear:
      print("\033[2J", end='', flush=True) 
    print("\033[H", end='', flush=True)


  def render_frame(self):
    self.reset()
    
    ris = ""
    for y in range(self.h):
      ris += "".join(self.canvas[y])
    print(ris, end='', flush=True)


  def render_plot(self, which_plot = 'data'):

    match which_plot:
      case 'data':
        plot = self.data_plot
      case 'interpol':
        plot = self.interpol_plot


    if plot.can_plot:
      
      # axis
      self.insert_string_vertical(self.char_map["vert"] * (plot.h + 1), plot.x - 1, plot.y, plot.color)
      self.insert_string_horizontal(self.char_map["hori"] * (plot.w - 4), plot.x - 1, plot.y + plot.h + 1, plot.color)
      
      # vertical ticks + labels
      for i in range(5):
        tick = Terminal.char_map['ld'] if i == 0 else Terminal.char_map['ru']
        label = f"{plot.y_values[i]:>6.{plot.round_y}f}{plot.measure_unit_y}{tick}"
        self.insert_string_horizontal(label, plot.x - 8, int(plot.y + (4 - i) * (plot.h + 1) / 4), plot.color)

      # horizontal labels (the first one is left-aligned to the axis, the others end on their tick).
      # Priority: last, first, middle, then the rest; a label is dropped if it would touch one already drawn.
      label_y = plot.y + plot.h + 2
      starts = [plot.x - 2] + [1 - len(plot.x_labels[i]) + int(plot.x - 2 + i * (plot.w - 4) / 4) for i in range(1, 5)]
      taken = []
      for i in (4, 0, 2, 1, 3):
        start, end = starts[i], starts[i] + len(plot.x_labels[i])
        if all(end + 1 <= t_start or start >= t_end + 1 for t_start, t_end in taken):
          taken.append((start, end))
          self.insert_string_horizontal(plot.x_labels[i], start, label_y, plot.color)

      # horizontal ticks
      tick_y = plot.y + plot.h + 1
      self.insert_string_horizontal(Terminal.char_map['ru'], plot.x, tick_y, plot.color)
      for i in range(1, 5):
        self.insert_string_horizontal(Terminal.char_map['ru'], int(plot.x - 2 + i * (plot.w - 4) / 4), tick_y, plot.color)

      # More nuanced ASCII shading based on proximity to integer coordinates
      for coords in plot.screen_data:
        channels = (len(coords) - 1) // 2
        for channel in range(channels):
          self.insert_char(f"{rgb(*coords[2 + 2 * channel])}*", int(round(coords[0])), int(round(coords[1 + 2 * channel])))

          if which_plot == 'data':
            self.insert_string_vertical(f"." * (self.data_plot.h - int(round(coords[1])) + 1), int(round(coords[0])), int(round(coords[1])) + 1, coords[2 + 2 * channel])


    
  def send_error(self, message, x, y):
    x_pos = x - len(message) // 2
    self.insert_string_horizontal(message, x_pos, y, (5, 3, 3))


  def insert_char(self, char, x, y, color=(5, 5, 5)):
    try:
      self.canvas[y][x] = rgb(*color) + char + RESET
    except IndexError:
      ...


  def insert_string_horizontal(self, string, x, y, color=(5, 5, 5)):
    try:
      for index, char in enumerate(string):
        self.canvas[y][x + index] = rgb(*color) + char
      self.canvas[y][x + len(string) - 1] += RESET
    except IndexError:
      ...


  def insert_string_vertical(self, string, x, y, color=(5, 5, 5)):
    try:
      for index, char in enumerate(string):
        self.canvas[y + index][x] = rgb(*color) + char
      self.canvas[y + len(string) - 1][x] += RESET
    except IndexError:
      ...


  def reset_canvas(self):
    self.canvas = [[" " for i in range(self.w)] for j in range(self.h)]


  def insert_box(self, x, y, w, h, color=(5, 5, 5)):
    # rounded borders
    self.insert_char(self.char_map["lu"], x, y, color)
    self.insert_char(self.char_map["ld"], x, y + h, color)
    self.insert_char(self.char_map["rd"], x + w, y + h, color)
    self.insert_char(self.char_map["ru"], x + w, y, color)

    # quad edges
    self.insert_string_horizontal(self.char_map["hori"] * (w - 1), x + 1, y, color)
    self.insert_string_horizontal(self.char_map["hori"] * (w - 1), x + 1, y + h, color)
    self.insert_string_vertical(self.char_map["vert"] * (h - 1), x, y + 1, color)
    self.insert_string_vertical(self.char_map["vert"] * (h - 1), x + w, y + 1, color)
    

  def insert_colored_frame(self, x, y, w, h, text, color):
    self.insert_box(x, y, w, h, color)
    self.insert_string_horizontal(text, x + 3, y, color)


  def update_data_from_file(self, force_update=False):
    c, m, update_request = self.file_manager.load_data_from_file()

    if update_request or force_update: 
      c = self.color_plot(c, self.data_plot.color)
      self.data_plot.set_plot_data(c, m)
    
    return update_request or force_update
    
  
  def color_plot(self, c, color):
    '''Adds the color to the points that don't have one yet. `c` is the FileManager's persistent
    list, so only the points appended since the last call need work (a new list means a reset).'''
    if c is not self.colored_list:
      self.colored_list, self.colored_upto = c, 0

    for i in range(self.colored_upto, len(c)):
      if len(c[i]) == 2:
        c[i] = (*c[i], color)

    self.colored_upto = len(c)
    return c


  def update_interpol(self):

    lunghezza_interpol = len(self.interpol_data)
    lunghezza_plot = len(self.data_plot.original)

    delta_elements = lunghezza_plot - lunghezza_interpol

    if delta_elements > 0 and len(self.data_plot.original) > 2 and not self.finished:

      # ordinary least squares on the tail of the data (last 50 points, or a fifth of the data if larger)
      window = self.data_plot.original[-max(50, len(self.data_plot.original) // 5):]
      x = [coords[0] for coords in window]
      y = [coords[1] for coords in window]

      x_mean = sum(x) / len(x)
      y_mean = sum(y) / len(y)

      num = sum((x[i] - x_mean) * (y[i] - y_mean) for i in range(len(x)))
      den = sum((x[i] - x_mean) ** 2 for i in range(len(x)))
      total_time = None

      # stalled / degenerate window (flat or decreasing progress, identical x): no valid slope
      if den > 0:
        m = num / den
        b = y_mean - m * x_mean
        if m > 0:
          total_time = (100 - b) / m

      # keep the last estimate if the new one can't be computed; with no history, add no point
      if total_time is None and self.interpol_data:
        total_time = self.interpol_data[-1][1]

      for i in range(delta_elements if total_time is not None else 0):
        self.interpol_data.append((self.data_plot.original[-1][0], total_time, self.interpol_plot.color, total_time - self.data_plot.original[-1][0], self.interpol_plot.second_color))

    elif delta_elements < -1 and len(self.data_plot.original) > 2:
      self.finished = False
      self.interpol_data = []

    # check for finished work
    try:
      if self.data_plot.original[-1][1] >= 100 and not self.finished:
        self.finished = True
        self.interpol_data.append((self.data_plot.original[-1][0], self.data_plot.original[-1][0], self.interpol_plot.color, 0, self.interpol_plot.second_color))
    except IndexError:
      ...

    if self.args.i == "y":
      self.interpol_plot.set_plot_data(self.interpol_data, "", channels=2)


  def wait(self, seconds=1):
    time.sleep(seconds)


  def flip(self, fps=60):
    self.frame_number += 1
    self.render_frame()
    self.partial_frame_time = time.perf_counter() - self.start_frame_time
    self.wait(max(0, (1 / fps) - self.partial_frame_time))
    self.total_frame_time = time.perf_counter() - self.start_frame_time

  
  def get_fps(self):
    return self.partial_frame_time, self.total_frame_time
  
# ----------------------------------------------------------------
# ----------------------------------------------------------------
# ----------------------------------------------------------------


if __name__ == "__main__":
  
  def positive_int(value):
    try:
      number = int(value)
    except ValueError:
      raise argparse.ArgumentTypeError(f"'{value}' is not an integer")
    if number <= 0:
      raise argparse.ArgumentTypeError(f"'{value}' must be a positive integer")
    return number

  def positive_float(value):
    try:
      number = float(value)
    except ValueError:
      raise argparse.ArgumentTypeError(f"'{value}' is not a number")
    if not number > 0 or number == float("inf"):
      raise argparse.ArgumentTypeError(f"'{value}' must be a positive, finite number")
    return number

  parser = argparse.ArgumentParser()
  parser.add_argument("-t", default="seconds", choices=["seconds", "elements"])
  parser.add_argument("-n", default=30, type=positive_int)
  parser.add_argument("-i", default="y", choices=["y", "n"])
  parser.add_argument("-u", default=0.5, type=positive_float)
  parser.add_argument("-f", required=True)

  args = parser.parse_args()  

  print("\033[?25l")
  terminal = Terminal(args)
  terminal.interpol_plot.track_last_tail(args.n, args.t)
  
  try:
    while 1:

      terminal.data_plot.set_y_limits(0, 100)
  
      if args.i == "y":
        y_interpol = [min(coords[1], coords[3]) for coords in terminal.interpol_data]
        limite = min(y_interpol) if len(y_interpol) > 2 else 1
        terminal.interpol_plot.set_y_limits(min(0, limite), None)
      
      update = terminal.update()
      if args.i == "y":
        x1, y1, x2, y2 = 1, 1, (terminal.w - 2) // 2, int(4 * terminal.h / 5) - 2
        terminal.data_plot.set_boundaries(x1, y1, x2 - x1, y2 - y1)
      elif args.i == "n":
        x1, y1, x2, y2 = 1, 1, terminal.w - 2, int(4 * terminal.h / 5) - 2
        terminal.data_plot.set_boundaries(x1, y1, x2 - x1, y2 - y1)


      if args.i == "y":
        x1, y1, x2, y2 = (terminal.w) // 2 + 2, 1, terminal.w - 3, int(4 * terminal.h / 5) - 2
        terminal.interpol_plot.set_boundaries(x1, y1, x2 - x1, y2 - y1)

      update = terminal.update_data_from_file(force_update=update)
      
      if not update:
        terminal.wait(0.05)   # idle: avoid spinning the CPU while waiting for file changes / resize
        continue

      terminal.reset_canvas()


      if args.i == "y":
        terminal.insert_colored_frame(terminal.w // 2 + 1, 0, terminal.w // 2 - 2, int(4 * terminal.h / 5) - 1, "ETA section", (5, 2, 1))
        terminal.insert_colored_frame(0, 0, terminal.w // 2, int(4 * terminal.h / 5) - 1, "Plot section", (2, 3, 4))
      elif args.i == "n":
        terminal.insert_colored_frame(0, 0, terminal.w, int(4 * terminal.h / 5) - 1, "Plot section", (2, 3, 4))
      
      terminal.insert_colored_frame(0, int(4 * terminal.h / 5), terminal.w - 1, int(terminal.h / 5), "Data section", (2, 5, 3))

      terminal.update_interpol()

      terminal.render_plot('data')
      if args.i == "y":
        terminal.render_plot('interpol')

      # name and lenght of the file
      terminal.insert_string_horizontal(f"Reporting '{terminal.args.f}', with {terminal.data_plot.analytics['len']} entries.", 2, int(4 * terminal.h / 5) + 2)
      
      # current progress
      terminal.insert_string_horizontal(f"{'Current progress:':<27} {terminal.data_plot.analytics['current_perc']:.1f}%", terminal.w // 2, int(4 * terminal.h / 5) + 2, terminal.data_plot.color)

      # interpolation data
      if len(terminal.interpol_data) > 2:
        terminal.insert_string_horizontal(f"{'TOTAL expected time:':<27} {terminal.interpol_data[-1][1]:.1f}s", terminal.w // 2, int(4 * terminal.h / 5) + 3, terminal.interpol_plot.color)
        terminal.insert_string_horizontal(f"{'ELAPSED time:':<27} {terminal.interpol_data[-1][0]:.1f}s", terminal.w // 2, int(4 * terminal.h / 5) + 4)
        terminal.insert_string_horizontal(f"{'ESTIMATED remaining time:':<27} {terminal.interpol_data[-1][3]:.1f}s", terminal.w // 2, int(4 * terminal.h / 5) + 5, terminal.interpol_plot.second_color)

      rendering_fps, capped_fps = terminal.get_fps()
      terminal.insert_string_horizontal(f"{'Rendering FPS:':<27} {1 / rendering_fps:.2f}", 2, int(4 * terminal.h / 5) + 3)
      terminal.insert_string_horizontal(f"{'Capped FPS:':<27} {1 / capped_fps:.2f}", 2, int(4 * terminal.h / 5) + 4)
      terminal.insert_string_horizontal(f"{'File readings:':<27} {terminal.file_manager.readings:.0f}", 2, int(4 * terminal.h / 5) + 5)

      terminal.flip(1 / args.u)

    
  except KeyboardInterrupt:
    pass

  finally:
    terminal.reset(clear=True)
    print(RESET + "\033[?25h")   # reset colors and show the cursor again
