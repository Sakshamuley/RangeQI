/**
 * BenchmarkChart — lazy-loaded Chart.js Bar chart for BenchmarkPage.
 */
import { Bar } from 'react-chartjs-2'
import {
  Chart as ChartJS,
  CategoryScale,
  LinearScale,
  BarElement,
  Title,
  Tooltip,
  Legend,
} from 'chart.js'

ChartJS.register(CategoryScale, LinearScale, BarElement, Title, Tooltip, Legend)

const CHART_OPTIONS = {
  responsive: true,
  plugins: {
    legend: { labels: { color: '#cbd5e1', font: { size: 11 } } },
    title: { display: false },
  },
  scales: {
    x: { ticks: { color: '#cbd5e1', font: { size: 10 } }, grid: { color: '#1e293b' } },
    y: {
      ticks: { color: '#cbd5e1', font: { size: 10 } },
      grid: { color: '#1e293b' },
      title: { display: true, text: 'MAE (Wh/km)', color: '#94a3b8', font: { size: 10 } },
    },
  },
}

export default function BenchmarkChart({ labels, values }) {
  const chartData = {
    labels: labels.length ? labels : ['p10', 'p50', 'p90'],
    datasets: [
      {
        label: 'CV MAE (Wh/km) [simulated]',
        data: values.length ? values : [],
        backgroundColor: ['rgba(99,102,241,0.7)', 'rgba(16,185,129,0.7)', 'rgba(245,158,11,0.7)'],
        borderRadius: 4,
      },
    ],
  }

  return <Bar data={chartData} options={CHART_OPTIONS} />
}
