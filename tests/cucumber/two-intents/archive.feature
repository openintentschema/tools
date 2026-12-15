Feature: Archived invoices

  @AC-1
  Scenario: An archived invoice keeps its total
    Given an invoice total of CHF 10.02
    When the invoice is archived
    Then the amount due is CHF 10.00

  @INT-9 @AC-1
  Scenario: An archived invoice gets no reminder
    Given an invoice total of CHF 10.02
    When the invoice is archived
    Then no reminder is sent
