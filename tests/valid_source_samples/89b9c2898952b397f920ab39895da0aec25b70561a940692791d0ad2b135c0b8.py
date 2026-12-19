try:
    pass
except A:
    try:
        pass
    except B:
        pass
    except C:
        pass
    except:
        pass
except D:
    pass
except:
    pass

try:
    pass
except A:
    pass
else:
    try:
        pass
    finally:
        pass
