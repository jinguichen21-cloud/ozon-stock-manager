#!/usr/bin/env python3
"""
Ozon 库存管理工具
支持：查询仓库列表、按 task_id 获取商品信息、批量更新库存
"""

import os
import sys
import json
import argparse
import requests

BASE_URL = "https://api-seller.ozon.ru"
DEFAULT_STOCK = 9999


def load_config_file():
    """尝试从脚本同级目录的 ../ozon_config.json 读取配置"""
    config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ozon_config.json")
    if os.path.exists(config_path):
        with open(config_path, "r") as f:
            return json.load(f)
    return {}


def get_headers():
    client_id = os.getenv("OZON_CLIENT_ID")
    api_key = os.getenv("OZON_API_KEY")
    if not client_id or not api_key:
        cfg = load_config_file()
        client_id = client_id or cfg.get("OZON_CLIENT_ID")
        api_key = api_key or cfg.get("OZON_API_KEY")
    if not client_id or not api_key:
        print("❌ 请设置环境变量 OZON_CLIENT_ID 和 OZON_API_KEY，或在 ozon_config.json 中配置")
        sys.exit(1)
    return {
        "Client-Id": client_id,
        "Api-Key": api_key,
        "Content-Type": "application/json",
    }


def list_warehouses():
    """查询卖家仓库列表"""
    resp = requests.post(f"{BASE_URL}/v1/warehouse/list", headers=get_headers(), json={}, timeout=15)
    resp.raise_for_status()
    warehouses = resp.json().get("result", [])
    if not warehouses:
        print("⚠️  未找到任何仓库，请先在 Ozon 卖家后台创建仓库")
        return []
    for w in warehouses:
        print(f"  仓库 ID: {w['warehouse_id']}  |  名称: {w.get('name', 'N/A')}  |  FBS: {w.get('is_rfbs', 'N/A')}")
    return warehouses


def get_products_by_task(task_id: str):
    """通过上传 task_id 获取商品的 product_id 和 offer_id 列表"""
    resp = requests.post(
        f"{BASE_URL}/v1/product/import/info",
        headers=get_headers(),
        json={"task_id": int(task_id)},
        timeout=15,
    )
    resp.raise_for_status()
    items = resp.json().get("result", {}).get("items", [])
    products = []
    for it in items:
        pid = it.get("product_id", 0)
        oid = it.get("offer_id", "")
        status = it.get("status", "")
        errors = it.get("errors", [])
        products.append({"product_id": pid, "offer_id": oid, "status": status, "errors": errors})
    return products


def get_products_by_offer_ids(offer_ids: list):
    """通过 offer_id 列表查询 product_id"""
    resp = requests.post(
        f"{BASE_URL}/v2/product/info/list",
        headers=get_headers(),
        json={"offer_id": offer_ids},
        timeout=15,
    )
    resp.raise_for_status()
    items = resp.json().get("result", {}).get("items", [])
    return [{"product_id": it["id"], "offer_id": it.get("offer_id", "")} for it in items]


def update_stocks(warehouse_id: int, products: list, stock: int = DEFAULT_STOCK):
    """批量更新库存，每次最多 100 条"""
    stocks_payload = []
    for p in products:
        pid = p.get("product_id", 0)
        oid = p.get("offer_id", "")
        if pid == 0 and not oid:
            continue
        entry = {"stock": stock, "warehouse_id": warehouse_id}
        if pid:
            entry["product_id"] = pid
        if oid:
            entry["offer_id"] = oid
        stocks_payload.append(entry)

    if not stocks_payload:
        print("⚠️  没有可更新的商品")
        return

    # 分批，每批最多 100
    for i in range(0, len(stocks_payload), 100):
        batch = stocks_payload[i : i + 100]
        resp = requests.post(
            f"{BASE_URL}/v2/products/stocks",
            headers=get_headers(),
            json={"stocks": batch},
            timeout=30,
        )
        resp.raise_for_status()
        result = resp.json().get("result", [])
        ok = sum(1 for r in result if not r.get("errors"))
        fail = sum(1 for r in result if r.get("errors"))
        print(f"  批次 {i // 100 + 1}: 成功 {ok}, 失败 {fail}")
        if fail:
            for r in result:
                if r.get("errors"):
                    print(f"    ❌ offer_id={r.get('offer_id')} product_id={r.get('product_id')}: {r['errors']}")

    print(f"✅ 库存更新完成，共处理 {len(stocks_payload)} 个 SKU，库存设为 {stock}")


def main():
    parser = argparse.ArgumentParser(description="Ozon 库存管理工具")
    sub = parser.add_subparsers(dest="command", help="子命令")

    # warehouses
    sub.add_parser("warehouses", help="查询仓库列表")

    # update
    up = sub.add_parser("update", help="更新库存")
    up.add_argument("--task-id", help="通过上传 task_id 获取商品列表并更新库存")
    up.add_argument("--offer-ids", help="逗号分隔的 offer_id 列表")
    up.add_argument("--product-ids", help="逗号分隔的 product_id 列表")
    up.add_argument("--warehouse-id", type=int, help="仓库 ID（不指定则自动选第一个）")
    up.add_argument("--stock", type=int, default=DEFAULT_STOCK, help=f"库存数量（默认 {DEFAULT_STOCK}）")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    if args.command == "warehouses":
        print("📦 查询 Ozon 仓库列表...")
        list_warehouses()
        return

    if args.command == "update":
        # 确定仓库
        wh_id = args.warehouse_id
        if not wh_id:
            print("📦 未指定仓库，自动查询...")
            whs = list_warehouses()
            if not whs:
                sys.exit(1)
            wh_id = whs[0]["warehouse_id"]
            print(f"  → 使用仓库: {wh_id}")

        # 确定商品列表
        products = []
        if args.task_id:
            print(f"🔍 通过 task_id={args.task_id} 查询商品...")
            products = get_products_by_task(args.task_id)
            imported = [p for p in products if p["status"] == "imported"]
            print(f"  找到 {len(products)} 个商品，其中 {len(imported)} 个已导入")
            products = imported
        elif args.offer_ids:
            oids = [x.strip() for x in args.offer_ids.split(",") if x.strip()]
            print(f"🔍 通过 offer_ids 查询 {len(oids)} 个商品...")
            products = get_products_by_offer_ids(oids)
        elif args.product_ids:
            pids = [int(x.strip()) for x in args.product_ids.split(",") if x.strip()]
            products = [{"product_id": pid, "offer_id": ""} for pid in pids]
        else:
            print("❌ 请指定 --task-id、--offer-ids 或 --product-ids")
            sys.exit(1)

        if not products:
            print("⚠️  没有找到可更新的商品")
            sys.exit(1)

        print(f"📝 准备更新 {len(products)} 个商品的库存为 {args.stock}...")
        update_stocks(wh_id, products, args.stock)


if __name__ == "__main__":
    main()
