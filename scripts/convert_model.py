# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Real-ESRGAN general x4v3 (.pth oficial) -> models/enhance.onnx. Se rulează o singură dată, fără PyTorch.

Cele două rețele (cu și fără eliminare de zgomot) sunt amestecate în graf prin intrarea `dn` (0..1).
"""
import pickle
import sys
import zipfile
from pathlib import Path

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper


def load_pth(path):
    """Citește doar tensori; orice altă clasă din pickle este refuzată."""
    z = zipfile.ZipFile(path)
    root = z.namelist()[0].split("/")[0]

    def rebuild(storage, offset, size, stride, *_):
        n = int(np.prod(size)) if size else 1
        return storage[offset:offset + n].reshape(size).copy()

    class Safe(pickle.Unpickler):
        def find_class(self, mod, name):
            if (mod, name) == ("torch._utils", "_rebuild_tensor_v2"):
                return rebuild
            if (mod, name) == ("collections", "OrderedDict"):
                from collections import OrderedDict
                return OrderedDict
            if mod == "torch" and name == "FloatStorage":
                return np.float32
            raise pickle.UnpicklingError(f"Clasă nepermisă: {mod}.{name}")

        def persistent_load(self, pid):
            return np.frombuffer(z.read(f"{root}/data/{pid[2]}"), pid[1])
    data = Safe(z.open(f"{root}/data.pkl")).load()
    return data.get("params_ema") or data.get("params") or data


def build(clean, keep, out):
    init, nodes = [], [helper.make_node("Constant", [], ["one"], value=numpy_helper.from_array(np.float32(1)))]
    nodes.append(helper.make_node("Sub", ["one", "dn"], ["kp"]))

    def blended(key, shape=None):
        for tag, src, w in (("a", clean, "dn"), ("b", keep, "kp")):
            v = src[key] if shape is None else src[key].reshape(shape)
            init.append(numpy_helper.from_array(v.astype(np.float32), f"{key}.{tag}"))
            nodes.append(helper.make_node("Mul", [f"{key}.{tag}", w], [f"{key}.{tag}w"]))
        nodes.append(helper.make_node("Add", [f"{key}.aw", f"{key}.bw"], [key]))
        return key
    idx = sorted({int(k.split(".")[1]) for k in clean})
    cur = "x"
    for i in idx:
        w = clean[f"body.{i}.weight"]
        if w.ndim == 4:
            nodes.append(helper.make_node("Conv", [cur, blended(f"body.{i}.weight"), blended(f"body.{i}.bias")],
                                          [f"t{i}"], kernel_shape=[3, 3], pads=[1, 1, 1, 1]))
        else:
            nodes.append(helper.make_node("PRelu", [cur, blended(f"body.{i}.weight", (-1, 1, 1))], [f"t{i}"]))
        cur = f"t{i}"
    nodes.append(helper.make_node("DepthToSpace", [cur], ["up"], blocksize=4, mode="CRD"))
    init.append(numpy_helper.from_array(np.array([1, 1, 4, 4], np.float32), "scales"))
    nodes.append(helper.make_node("Resize", ["x", "", "scales"], ["base"], mode="nearest",
                                  coordinate_transformation_mode="asymmetric", nearest_mode="floor"))
    nodes.append(helper.make_node("Add", ["up", "base"], ["y"]))
    g = helper.make_graph(nodes, "realesr-general-x4v3", [
        helper.make_tensor_value_info("x", TensorProto.FLOAT, ["n", 3, "h", "w"]),
        helper.make_tensor_value_info("dn", TensorProto.FLOAT, [])],
        [helper.make_tensor_value_info("y", TensorProto.FLOAT, ["n", 3, "H", "W"])], init)
    m = helper.make_model(g, opset_imports=[helper.make_opsetid("", 17)])
    m.ir_version = 9
    onnx.checker.check_model(m)
    onnx.save(m, out)


if __name__ == "__main__":
    d = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parents[1] / "models")
    a, b = load_pth(d / "realesr-general-x4v3.pth"), load_pth(d / "realesr-general-wdn-x4v3.pth")
    # „wdn” = varianta care păstrează zgomotul (weak denoise)
    build(a, b, d / "enhance.onnx")
    print("scris:", d / "enhance.onnx")
