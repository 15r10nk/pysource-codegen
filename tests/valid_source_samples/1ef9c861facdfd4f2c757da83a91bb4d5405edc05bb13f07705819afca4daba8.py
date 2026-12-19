try:
    pass
except* None as error:
    pass
except* Exception:
    try:
        pass
    except:
        pass
else:
    pass
finally:
    pass

try:
    pass
except:
    try:
        pass
    except* Exception:
        pass
