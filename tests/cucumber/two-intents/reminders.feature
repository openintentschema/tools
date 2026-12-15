@INT-8
Feature: Reminders for unpaid invoices

  @AC-1
  Scenario: A reminder names the rounded total
    Given an invoice total of CHF 10.02
    When the reminder is sent
    Then the amount due is CHF 10.00

  @AC-3
  Scenario: A reminder follows after thirty days
    Given an invoice total of CHF 10.02
    When thirty days have passed
    Then a reminder goes out
