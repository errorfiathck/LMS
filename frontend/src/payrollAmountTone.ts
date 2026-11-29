export function payrollAmountTone(value: string | number, kind: 'earning' | 'deduction') {
 const amount = Number(value);
 if (!Number.isFinite(amount) || amount === 0) return '';
 const reducesPay = kind === 'deduction' ? amount > 0 : amount < 0;
 return reducesPay ? 'pay-amount-negative' : 'pay-amount-positive';
}
