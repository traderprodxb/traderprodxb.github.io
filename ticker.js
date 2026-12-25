const tickerContainer = document.getElementById('live-ticker-container');

if (tickerContainer) {
    tickerContainer.replaceChildren();
    tickerContainer.style.display = 'block';
    tickerContainer.setAttribute('role', 'region');
    tickerContainer.setAttribute('aria-label', 'Live market prices');

    const widget = document.createElement('div');
    widget.className = 'tradingview-widget-container';
    const tickerWidget = document.createElement('div');
    tickerWidget.className = 'tradingview-widget-container__widget';
    const note = document.createElement('p');
    note.className = 'market-data-note';
    note.textContent = 'Indicative quotes by TradingView; not BlackBull execution prices. Exchange delays may apply.';
    widget.append(tickerWidget, note);
    tickerContainer.appendChild(widget);

    const script = document.createElement('script');
    script.src = 'https://s3.tradingview.com/external-embedding/embed-widget-ticker-tape.js';
    script.async = true;
    script.textContent = JSON.stringify({
        symbols: [
            { proName: 'NASDAQ:NDX', title: 'USTECH' },
            { proName: 'OANDA:XAUUSD', title: 'XAUUSD' },
            { proName: 'TVC:USOIL', title: 'WTI' },
            { proName: 'FX:EURUSD', title: 'EURUSD' },
            { proName: 'FX:USDJPY', title: 'USDJPY' },
            { proName: 'COINBASE:BTCUSD', title: 'BTCUSD' },
            { proName: 'COINBASE:ETHUSD', title: 'ETHUSD' },
            { proName: 'NASDAQ:TSLA', title: 'TSLA' }
        ],
        showSymbolLogo: false,
        colorTheme: 'light',
        isTransparent: true,
        displayMode: 'adaptive',
        locale: 'en'
    });
    script.onerror = () => {
        note.textContent = 'Market data is temporarily unavailable.';
    };
    tickerWidget.appendChild(script);
}
