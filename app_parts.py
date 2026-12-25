"""Puts the methods kept in the app_*.py files back onto the App class.

The methods use the names (colors, fonts, helpers) of display_control, including ones
that change while the program starts, so each is bound to that module's globals."""
import types


def adopt(cls, namespace, *parts):
    def bind(f):
        made = types.FunctionType(f.__code__, namespace, f.__name__, f.__defaults__, f.__closure__)
        made.__kwdefaults__, made.__doc__ = f.__kwdefaults__, f.__doc__
        made.__qualname__ = f"{cls.__name__}.{f.__name__}"
        made.__dict__.update(f.__dict__)
        return made

    for part in parts:
        for name, value in vars(part).items():
            if isinstance(value, types.FunctionType):
                setattr(cls, name, bind(value))
            elif isinstance(value, (staticmethod, classmethod)):
                setattr(cls, name, type(value)(bind(value.__func__)))
            elif isinstance(value, property):
                setattr(cls, name, property(*(f and bind(f) for f in (value.fget, value.fset, value.fdel))))
