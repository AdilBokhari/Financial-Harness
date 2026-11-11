"""Read-only direct provider probe, independent of a running app and its stream."""
import asyncio

import httpx

from backend.app.config import Settings
from backend.app.market import Market
from backend.app.research import Research, fact_value
from backend.app.sec import SEC
from backend.app.storage import Store


async def main():
    settings = Settings()
    store = Store(settings.data_dir)
    async with httpx.AsyncClient(timeout=35) as client:
        research = Research(Market(settings, store, client), SEC(settings, store, client))
        result = await research.financials("AAPL")
        data = result["data"]
        print('Annual fiscal periods:', [r['end'] for r in data['annual']])
        print('Latest revenue:', fact_value(data['annual'][0], 'revenue'))
        print('Quarterly periods:', [r['end'] for r in data['quarterly'][:4]])
        print('Sources:', len(result['sources']))
        print('Annual-basis P/E:', data['valuation']['annual_pe'])
        print('Warnings:', result['warnings'])
    store.close()


if __name__ == '__main__':
    asyncio.run(main())
