
import socket, errno
for port in (8000, 8001, 8080, 8888, 8765, 9000, 3000, 5000):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        print("BIND OK", port)
    except OSError as exc:
        print("BIND FAIL", port, exc.errno, errno.errorcode.get(exc.errno, ""), exc.strerror)
    finally:
        s.close()
