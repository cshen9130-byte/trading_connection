# ASCII: say whether a path is a file or a folder.
import os
import sys

path = sys.argv[1]
print("exists", os.path.exists(path))
print("isfile", os.path.isfile(path))
print("isdir", os.path.isdir(path))
if os.path.isdir(path):
    print("inside", os.listdir(path))
elif os.path.isfile(path):
    data = open(path, "rb").read(16)
    print("size", os.path.getsize(path))
    print("head", list(data))
