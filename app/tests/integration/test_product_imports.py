"""CSV product imports through the API (issue #25)."""

import pytest
from fastapi.testclient import TestClient

from app.__main__ import app

HEADER = "SKU,Name,Price,VAT rate,Barcode\n"


@pytest.fixture
def client(shop_api):
    with TestClient(app, headers={"X-Organisation-ID": str(shop_api[0])}) as client:
        yield client


def upload(client, csv):
    response = client.post("/products/imports", content=csv.encode(),
                           headers={"Content-Type": "text/csv"})
    assert response.status_code == 201, response.text
    result = response.json()
    assert client.get(f"/products/imports/{result['id']}").json() == result
    return result


def test_valid_rows_are_created_and_invalid_rows_reported(client):
    client.post("/products", json={"sku": "TAKEN", "name": "Taken", "price_pence": 1})
    client.post("/products/TAKEN/barcodes", json={"value": "999"})
    csv = HEADER + (
        "COLA,Cola 330ml can,£0.90,,5000112637922\n"
        "CRISPS,Ready salted crisps,0.85,zero,\n"
        "BAD-PRICE,Bad price,1.234,,\n"
        ",No SKU,1.00,,\n"
        "BAD-VAT,Bad VAT,1.00,luxury,\n"
        "CLASH,Barcode clash,1.00,,999\n"
        "COLA,Cola again,0.95,,\n"
        "\n"
    )

    result = upload(client, csv)

    assert (result["created"], result["updated"]) == (2, 0)
    assert [(row["line"], row["reason"]) for row in result["rejected"]] == [
        (4, "price: Decimal input should have no more than 2 decimal places"),
        (5, "sku: Field required"),
        (6, "vat_rate: Input should be 'standard', 'reduced', 'zero' or 'exempt'"),
        (7, "Barcode 999 is already on TAKEN"),
        (8, "SKU repeated in this file"),
    ]
    cola = client.get("/products/by-barcode/5000112637922").json()
    assert cola["product"] == {
        "sku": "COLA", "name": "Cola 330ml can", "quantity": 0, "price_pence": 90,
        "vat_rate": "standard", "archived": False,
    }
    assert client.get("/products/CRISPS").json()["vat_rate"] == "zero"


def test_uploading_again_updates_existing_skus_without_duplicates(client):
    first = HEADER + "COLA,Cola,0.90,,5000112637922\nCRISPS,Crisps,0.85,,\n"
    changed = HEADER + "COLA,Cola,0.95,,5000112637922\nCRISPS,Crisps,0.85,,\n"

    assert upload(client, first)["created"] == 2
    again = upload(client, first)
    repriced = upload(client, changed)

    assert (again["created"], again["updated"], again["unchanged"]) == (0, 0, 2)
    assert (repriced["created"], repriced["updated"], repriced["unchanged"]) == (0, 1, 1)
    assert client.get("/products/COLA").json()["price_pence"] == 95
    assert len(client.get("/products").json()) == 2
    assert len(client.get("/products/COLA/barcodes").json()) == 1


def test_large_file_is_imported_in_one_request(client):
    csv = HEADER + "".join(f"SKU-{n},Product {n},1.{n % 100:02d},,BC{n}\n" for n in range(5000))

    result = upload(client, csv)

    assert (result["created"], result["rejected"]) == (5000, [])
    assert client.get("/products/by-barcode/BC4999").json()["product"]["sku"] == "SKU-4999"


def test_file_without_required_columns_is_refused(client):
    response = client.post("/products/imports", content=b"sku,title\nA,B\n",
                           headers={"Content-Type": "text/csv"})

    assert response.status_code == 422
    assert response.json()["detail"] == "Missing columns: name, price"


def test_unknown_import_is_404(client):
    assert client.get("/products/imports/00000000-0000-0000-0000-000000000000").status_code == 404
