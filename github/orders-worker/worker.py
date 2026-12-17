"""Demo worker: asks the shop API for new orders and processes them."""
import json
import os
import time
from urllib.request import urlopen


def fetch_orders():
    with urlopen(os.environ["API_URL"], timeout=5) as response:
        return json.load(response)


while True:
    try:
        for order_id, status in fetch_orders():
            print("processing", order_id, status)
    except OSError as error:
        print("shop API unreachable, retrying:", error)
    time.sleep(10)
