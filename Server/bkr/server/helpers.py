
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.

from lxml.etree import Element
from bkr.server import util
import six

def make_link(url, text, elem_class=None, **kwargs):
    # make an <a> element
    a = Element('a', href=util.url(url))
    a.text = six.text_type(text)
    if elem_class:
        a.attrib['class'] = elem_class
    a.attrib.update(kwargs)
    return a

def make_fake_link(name=None,id=None,text=None,attrs=None):
    # make something look like a href
    a  = Element('a')
    a.attrib['class'] = "link"
    a.attrib['style'] = "color:#22437f;cursor:pointer"
    if name is not None:
        a.attrib['name'] = name
    if id is not None:
        a.attrib['id'] = id
    if text is not None:
        a.text = '%s ' % text
    if attrs is not None:
        for k,v in attrs.items():
            a.attrib[k] = v
    return a
