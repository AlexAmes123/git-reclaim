from __future__ import annotations

import unittest

from git_reclaim.ast_extract import extract_symbols, normalize_body_hash
from git_reclaim.languages import spec_for_name


class TestAstExtract(unittest.TestCase):
    def test_python_functions_classes_methods_decorators(self) -> None:
        src = b"""
import os

@lru_cache(maxsize=128)
def compute_tax(amount: float) -> float:
    return amount * 0.2

class BillingService:
    @staticmethod
    def format_cents(cents: int) -> str:
        return f"${cents / 100:.2f}"

    def charge(self, amount: float) -> bool:
        return amount > 0
"""
        syms = extract_symbols(src, spec_for_name("python"))  # type: ignore[arg-type]
        by_key = {(s.kind, s.qualified_name): s for s in syms}

        self.assertIn(("function", "compute_tax"), by_key)
        self.assertIn(("class", "BillingService"), by_key)
        self.assertIn(("method", "BillingService.format_cents"), by_key)
        self.assertIn(("method", "BillingService.charge"), by_key)

        tax = by_key[("function", "compute_tax")]
        self.assertTrue(tax.body.startswith("@lru_cache"))
        self.assertTrue(tax.signature.startswith("def compute_tax"))
        self.assertEqual(tax.start_line, 4)

    def test_javascript_functions_classes_arrows(self) -> None:
        src = b"""
export function greet(name) {
  return `hello ${name}`;
}

export const retryDelay = (attempt) => Math.pow(2, attempt) * 100;

class Cache {
  get(key) {
    return this.map.get(key);
  }
}
"""
        syms = extract_symbols(src, spec_for_name("javascript"))  # type: ignore[arg-type]
        keys = {(s.kind, s.qualified_name) for s in syms}
        self.assertEqual(
            keys,
            {
                ("function", "greet"),
                ("function", "retryDelay"),
                ("class", "Cache"),
                ("method", "Cache.get"),
            },
        )

    def test_typescript_and_tsx_types(self) -> None:
        src = b"""
export interface UserProfile {
  id: string;
}

export type Role = "admin" | "viewer";

export function Button({ label }: { label: string }) {
  return <button>{label}</button>;
}
"""
        syms = extract_symbols(src, spec_for_name("tsx"))  # type: ignore[arg-type]
        keys = {(s.kind, s.qualified_name) for s in syms}
        self.assertIn(("type", "UserProfile"), keys)
        self.assertIn(("type", "Role"), keys)
        self.assertIn(("function", "Button"), keys)

    def test_go_functions_methods_types(self) -> None:
        src = b"""
package store

type Cache struct {
    size int
}

func NewCache(size int) *Cache {
    return &Cache{size: size}
}

func (c *Cache) Size() int {
    return c.size
}
"""
        syms = extract_symbols(src, spec_for_name("go"))  # type: ignore[arg-type]
        keys = {(s.kind, s.qualified_name) for s in syms}
        self.assertEqual(
            keys,
            {
                ("type", "Cache"),
                ("function", "NewCache"),
                ("method", "Cache.Size"),
            },
        )

    def test_rust_functions_impl_methods_types(self) -> None:
        src = b"""
pub struct Worker {
    id: u32,
}

pub enum State {
    Idle,
    Busy,
}

pub trait Runnable {
    fn run(&self);
}

impl Worker {
    pub fn start(&self) -> bool {
        true
    }
}

pub fn helper() -> usize {
    42
}
"""
        syms = extract_symbols(src, spec_for_name("rust"))  # type: ignore[arg-type]
        keys = {(s.kind, s.qualified_name) for s in syms}
        self.assertIn(("type", "Worker"), keys)
        self.assertIn(("type", "State"), keys)
        self.assertIn(("type", "Runnable"), keys)
        self.assertIn(("method", "Runnable.run"), keys)
        self.assertIn(("method", "Worker.start"), keys)
        self.assertIn(("function", "helper"), keys)

    def test_csharp_classes_records_interfaces_methods_and_attributes(self) -> None:
        src = b"""
namespace Billing;

[Serializable]
public class InvoiceService
{
    public InvoiceService(int timeout) {}

    [HttpGet("/invoices")]
    public string GetInvoice(int id) => id.ToString();
}

public record Invoice(int Id, decimal Total);
public struct Money { public decimal Amount; }
public interface IBiller { void Charge(decimal amount); }
public enum Status { Pending, Paid }
public delegate void OnCharged(int id);
static int Add(int a, int b) => a + b;
"""
        syms = extract_symbols(src, spec_for_name("csharp"))  # type: ignore[arg-type]
        by_key = {(s.kind, s.qualified_name): s for s in syms}

        self.assertIn(("class", "InvoiceService"), by_key)
        self.assertIn(("method", "InvoiceService.InvoiceService"), by_key)
        self.assertIn(("method", "InvoiceService.GetInvoice"), by_key)
        self.assertIn(("type", "Invoice"), by_key)
        self.assertIn(("type", "Money"), by_key)
        self.assertIn(("type", "IBiller"), by_key)
        self.assertIn(("method", "IBiller.Charge"), by_key)
        self.assertIn(("type", "Status"), by_key)
        self.assertIn(("type", "OnCharged"), by_key)
        self.assertIn(("function", "Add"), by_key)

        get_inv = by_key[("method", "InvoiceService.GetInvoice")]
        self.assertTrue(get_inv.body.startswith("[HttpGet"))
        self.assertTrue(get_inv.signature.startswith("public string GetInvoice"))

    def test_language_aliases(self) -> None:
        for alias in ("csharp", "c#", "cs", "C#", "CS"):
            spec = spec_for_name(alias)
            self.assertIsNotNone(spec)
            self.assertEqual(spec.name, "csharp")  # type: ignore[union-attr]

    def test_normalize_body_hash_ignores_whitespace(self) -> None:
        h1 = normalize_body_hash("def f():\n    return 1\n")
        h2 = normalize_body_hash("  def f():\n\n\t\treturn 1   ")
        self.assertEqual(h1, h2)


if __name__ == "__main__":
    unittest.main()
