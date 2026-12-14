# -*- coding: utf-8 -*-
import json
from pathlib import Path

state = {
    "runs": [
        {
            "id": "rx000-follow",
            "account": "rx000",
            "strategy": "follow",
            "status": "running",
            "text": "\u4e0b\u5355\u4fe1\u53f7\uff1a \u4ea4\u6613\u65e5\u671f\uff1a 2026-12-11 \u591a\u5934\uff1a 13.0 \u624b PB2701 \u7a7a\u5934\uff1a 2.0 \u624b CU2701",
            "signal": {
                "trade_date": "2026-12-11",
                "open_at": "2026-12-10 21:00:00",
                "close_at": "2026-12-11 14:55:00",
                "long": {
                    "product": "PB",
                    "name": "\u94c5",
                    "instrument": "pb2701",
                    "display": "PB2701",
                    "tick": 5.0,
                    "lots": 13,
                },
                "short": {
                    "product": "CU",
                    "name": "\u94dc",
                    "instrument": "cu2701",
                    "display": "CU2701",
                    "tick": 10.0,
                    "lots": 2,
                },
                "mode": "full",
            },
            "open_state": "pending",
            "close_state": "pending",
            "attempts": 0,
            "close_attempts": 0,
            "worker": None,
            "message": "\u4fe1\u53f7\u5df2\u6536\u4e0b\uff0c2026-12-10 21:00:00 \u5f00\u4ed3\uff0c2026-12-11 14:55:00 \u5e73\u4ed3",
            "updated": "2026-12-10 18:12:00",
            "log": ["2026-12-10 18:12:00 \u5df2\u653e\u5230\u670d\u52a1\u5668\uff0c21:00 \u7531\u672c\u673a\u5f00\u4ed3"],
        }
    ]
}
path = Path(r"C:\mom_trading\runtime\state.json")
path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
print("wrote", path, "bytes", path.stat().st_size)
