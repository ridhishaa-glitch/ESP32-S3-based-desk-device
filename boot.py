import storage
import board
import digitalio

# Extra button on GPIO13
button = digitalio.DigitalInOut(board.GPIO13)
button.direction = digitalio.Direction.INPUT
button.pull = digitalio.Pull.UP

# If button is pressed (False) at boot, mount USB as writable by PC.
# If not pressed, mount as writable by CircuitPython (for saving settings/tasks).
storage.remount("/", not button.value)