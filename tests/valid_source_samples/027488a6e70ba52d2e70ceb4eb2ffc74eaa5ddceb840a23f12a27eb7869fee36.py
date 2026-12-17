match x:
    case {**rest}: pass
    case C(a): pass
    case C(a=b): pass
    case C({**rest}): pass
