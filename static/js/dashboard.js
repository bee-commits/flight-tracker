let chartInstance = null;
let currentSelectedCity = "";

function renderChart(cityName, labels, prices) {
  const titleElem = document.getElementById('chartTitle');
  if (titleElem) {
    titleElem.innerText = `Price Trend: ${cityName}`;
  }

  const canvasElem = document.getElementById('myChart');
  if (!canvasElem) return;

  const ctx = canvasElem.getContext('2d');

  if (chartInstance) {
    chartInstance.destroy();
  }

  chartInstance = new Chart(ctx, {
    type: 'line',
    data: {
      labels: labels,
      datasets: [{
        label: 'Price (GBP)',
        data: prices,
        lineTension: 0.1,
        backgroundColor: 'rgba(0, 123, 255, 0.1)',
        borderColor: '#007bff',
        borderWidth: 3,
        pointBackgroundColor: '#007bff',
        pointRadius: 4,
        pointHoverRadius: 6,
        fill: true
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false }
      },
      scales: {
        x: {
          grid: { color: '#f0f0f0' },
          ticks: { color: '#6c757d' }
        },
        y: {
          grid: { color: '#f0f0f0' },
          ticks: {
            color: '#6c757d',
            callback: (val) => '£' + val.toLocaleString()
          }
        }
      }
    }
  });
}

function loadCityData(cityName) {
  if (!cityName) return;
  currentSelectedCity = cityName;

  // Update export anchor tag href directly
  const exportBtn = document.getElementById('exportButton');
  if (exportBtn) {
    exportBtn.href = `/export/${encodeURIComponent(cityName)}`;
  }

  fetch(`/api/history/${encodeURIComponent(cityName)}`)
    .then(response => {
      if (!response.ok) throw new Error('Network response error');
      return response.json();
    })
    .then(data => {
      const labels = data.map(item => item.date);
      const prices = data.map(item => item.price);
      renderChart(cityName, labels, prices);
    })
    .catch(err => console.error("Error loading price history:", err));
}

document.addEventListener("DOMContentLoaded", () => {
  const cityButtons = document.querySelectorAll('.city-btn');

  // 1. Check if a city is specified in the URL query parameters
  const urlParams = new URLSearchParams(window.location.search);
  const urlCity = urlParams.get('city');

  let targetBtn = null;

  if (urlCity) {
    // Find matching button by data-city attribute
    targetBtn = Array.from(cityButtons).find(
      btn => btn.getAttribute('data-city').toLowerCase() === urlCity.toLowerCase()
    );
  }

  // Fallback to the first city button if query param missing/invalid
  if (!targetBtn && cityButtons.length > 0) {
    targetBtn = cityButtons[0];
  }

  // Bind click listeners to all city buttons
  cityButtons.forEach(btn => {
    btn.addEventListener('click', function () {
      cityButtons.forEach(b => b.classList.remove('active'));
      this.classList.add('active');
      loadCityData(this.getAttribute('data-city'));
    });
  });

  // Trigger initial selection
  if (targetBtn) {
    targetBtn.click();
  }

  // 2. Share Functionality
  const shareButton = document.getElementById('shareButton');
  if (shareButton) {
    shareButton.addEventListener('click', () => {
      const shareUrl = `${window.location.origin}${window.location.pathname}?city=${encodeURIComponent(currentSelectedCity)}`;

      navigator.clipboard.writeText(shareUrl).then(() => {
        alert(`Link copied to clipboard for ${currentSelectedCity}!`);
      }).catch(() => {
        alert(`Could not copy link automatically. Shareable URL: ${shareUrl}`);
      });
    });
  }
});