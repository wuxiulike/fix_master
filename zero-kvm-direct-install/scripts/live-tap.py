import fcntl
import os
import struct
import sys
import time

x, y = map(int, sys.argv[1:])
assert 0 <= x < 1280 and 0 <= y < 720
fd = os.open('/dev/uinput', os.O_WRONLY)
try:
    for key, value in ((100, 1), (100, 3), (101, 330), (103, 0), (103, 1), (110, 1)):
        fcntl.ioctl(fd, 0x40045500 + key, value)
    fcntl.ioctl(fd, 0x405c5503, struct.pack('HHHH80sI', 3, 0x1234, 0x5678, 1, b'FixMaster live touchscreen', 0))
    for axis, limit in ((0, 1279), (1, 719)):
        fcntl.ioctl(fd, 0x401c5504, struct.pack('H2xiiiiii', axis, 0, 0, limit, 0, 0, 0))
    fcntl.ioctl(fd, 0x5501)
    time.sleep(1.0)
    def event(kind, code, value):
        os.write(fd, struct.pack('llHHi', 0, 0, kind, code, value))
    event(3, 0, x)
    event(3, 1, y)
    event(1, 330, 1)
    event(0, 0, 0)
    time.sleep(.12)
    event(1, 330, 0)
    event(0, 0, 0)
    time.sleep(.4)
finally:
    os.close(fd)
