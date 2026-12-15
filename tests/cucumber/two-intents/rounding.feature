@INT-7
Feature: Invoices round to five Rappen

  @AC-1
  Scenario: Round down
    Given an invoice total of CHF 10.02
    When the invoice is issued
    Then the amount due is CHF 10.00

  @AC-2
  Scenario: Round up
    Given an invoice total of CHF 10.03
    When the invoice is issued
    Then the amount due is CHF 10.05
