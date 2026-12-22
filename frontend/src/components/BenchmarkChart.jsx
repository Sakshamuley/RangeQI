/**
 * BenchmarkChart — Light-theme Chart.js bar chart for BenchmarkPage.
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
    legend: {
      labels: {
        color: '#3F5148',
        font: { size: 12, family: 'Inter, system-ui, sans-serif' },
      },
    },
    title: { display: false },
    tooltip: {
      backgroundColor: '#10201A',
      titleColor: '#FFFFFF',
      bodyColor: '#F6F7F4',
    },
  },
  scales: {
    x: {
      ticks: { color: '#3F5148', font: { size: 11 } },
      grid: { color: '#DDE3DC' },
    },
    y: {
      ticks: { color: '#3F5148', font: { size: 11 } },
      grid: { color: '#DDE3DC' },
      title: { display: true, text: 'MAE (Wh/km)', color: '#3F5148', font: { size: 11 } },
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
        backgroundColor: ['#5A7668', '#0E7A5F', '#E8A33D'],
        borderRadius: 6,
      },
    ],
  }

  return <Bar data={chartData} options={CHART_OPTIONS} />
}
