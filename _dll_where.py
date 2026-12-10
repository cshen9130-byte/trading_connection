# -*- coding: utf-8 -*-
import os
import openctp_ctp

root = os.path.dirname(openctp_ctp.__file__)
print("pkg", root)
for dirpath, dirnames, filenames in os.walk(root):
    for name in filenames:
        path = os.path.join(dirpath, name)
        print(os.path.getsize(path), path)
parent = os.path.dirname(root)
libs = os.path.join(parent, "openctp_ctp.libs")
print("libs_exists", os.path.isdir(libs))
if os.path.isdir(libs):
    for name in os.listdir(libs):
        path = os.path.join(libs, name)
        if os.path.isfile(path):
            print(os.path.getsize(path), path)
