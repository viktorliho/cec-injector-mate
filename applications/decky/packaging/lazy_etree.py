"""Load the optional XML introspection implementation only when requested."""
def __getattr__(name):
    from xml.etree import ElementTree
    return getattr(ElementTree, name)
