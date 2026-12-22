# Order strategy checklist

When asked to implement or change a strategy that sends orders, follow this before writing order code.

## Check the workbooks first

Read both files in this workspace:

- `exchange_order_types.xlsx` ¡ª order types each market accepts
- `strategy_order_types.xlsx` ¡ª open and close type each strategy on rx000, rx222, and rc20 uses

Use the market sheet to choose a type that exchange accepts. Use the strategy sheet so a new order matches, or deliberately changes, the type already recorded for that account.

## Refresh a stale workbook

If either file was last written more than 7 days ago, update it before implementing the strategy.

- Refresh `exchange_order_types.xlsx` from the current exchange rules and the CTP `OrderPriceType` list.
- Refresh `strategy_order_types.xlsx` from the order code that is actually deployed for rx000, rx222, and rc20.

## Update the strategy sheet after a type change

Any change to a strategy's open or close order type includes an update to `strategy_order_types.xlsx` in the same change. Record the account, strategy, action, order type, CTP fields, and price rule.

## SHFE and INE market orders

A market order on SHFE or INE is `AnyPrice` + IOC/FAK, with a protection price in `LimitPrice`. A buy protection is the worst acceptable buy price. A sell protection is the worst acceptable sell price. `FiveLevelPrice` is a CFFEX type. On SHFE it is only the fallback when the market order is rejected.
