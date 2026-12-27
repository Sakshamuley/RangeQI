import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import InputPage from '../pages/InputPage'
import * as client from '../api/client'

vi.mock('../api/client', async () => {
  const actual = await vi.importActual('../api/client')
  return {
    ...actual,
    getEVModels: vi.fn(),
    getEVModelsWithMeta: vi.fn(),
    geocode: vi.fn(),
    recommend: vi.fn(),
  }
})

function renderInput() {
  return render(
    <MemoryRouter initialEntries={['/']}>
      <Routes>
        <Route path="/" element={<InputPage />} />
        <Route path="/results/:scanId" element={<div>Navigated to Scan Page</div>} />
      </Routes>
    </MemoryRouter>
  )
}

describe('InputPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    client.getEVModels.mockResolvedValue([
      { id: 1, model_name: 'MG Comet EV', ex_showroom_price_lakh: null },
      { id: 2, model_name: 'Tata Nexon EV 45 kWh', ex_showroom_price_lakh: 16.5 },
    ])
    client.getEVModelsWithMeta.mockResolvedValue({ models: [], excludedNullCount: 0 })
  })

  it('shows unpublished price warning only when loaded EVs have null prices', async () => {
    const { unmount } = renderInput()
    expect(
      await screen.findByText(/unpublished for 1 of 2 EVs/i)
    ).toBeInTheDocument()
    unmount()

    client.getEVModels.mockResolvedValueOnce([
      { id: 1, model_name: 'EV 1', ex_showroom_price_lakh: 12.0 },
      { id: 2, model_name: 'EV 2', ex_showroom_price_lakh: 18.0 },
    ])
    renderInput()
    await waitFor(() => expect(client.getEVModels).toHaveBeenCalledTimes(2))
    expect(screen.queryByText(/unpublished/i)).not.toBeInTheDocument()
  })

  it('validates empty locations, identical origin/dest, and min > max price before submit', async () => {
    const user = userEvent.setup()
    renderInput()

    // Empty fields
    await user.click(screen.getByRole('button', { name: /Find Suitable EVs/i }))
    expect(screen.getByRole('alert')).toHaveTextContent(/enter an origin/i)

    // Same origin and destination
    await user.type(screen.getByLabelText(/^From$/i), 'Mumbai')
    await user.type(screen.getByLabelText(/^To$/i), 'Mumbai')
    await user.click(screen.getByRole('button', { name: /Find Suitable EVs/i }))
    expect(screen.getByRole('alert')).toHaveTextContent(/cannot be the same place/i)

    // Min price > max price
    await user.clear(screen.getByLabelText(/^To$/i))
    await user.type(screen.getByLabelText(/^To$/i), 'Pune')
    await user.type(screen.getByLabelText(/Min price/i), '30')
    await user.type(screen.getByLabelText(/Max price/i), '15')
    await user.click(screen.getByRole('button', { name: /Find Suitable EVs/i }))
    expect(screen.getByRole('alert')).toHaveTextContent(/Min price cannot be greater than max price/i)
    expect(client.recommend).not.toHaveBeenCalled()
  })

  it('auto-geocodes on submit if Locate was not clicked and navigates to /results/:scanId', async () => {
    const user = userEvent.setup()
    client.geocode
      .mockResolvedValueOnce({ place: 'Mumbai', lat: 19.076, lon: 72.877 })
      .mockResolvedValueOnce({ place: 'Pune', lat: 18.52, lon: 73.856 })
    client.recommend.mockResolvedValueOnce({ scan_id: 99, recommendations: [] })

    renderInput()
    await user.type(screen.getByLabelText(/^From$/i), 'Mumbai')
    await user.type(screen.getByLabelText(/^To$/i), 'Pune')
    await user.click(screen.getByRole('button', { name: /Find Suitable EVs/i }))

    expect(await screen.findByText(/Navigated to Scan Page/i)).toBeInTheDocument()
    expect(client.geocode).toHaveBeenCalledTimes(2)
    expect(client.recommend).toHaveBeenCalledTimes(1)
  })

  it('shows exact excluded-null count from X-Price-Filter-Excluded-Null header when filtering by price', async () => {
    const user = userEvent.setup()
    client.getEVModels.mockResolvedValue([
      { id: 1, model_name: 'EV 1', ex_showroom_price_lakh: 12.0 },
      { id: 2, model_name: 'EV 2', ex_showroom_price_lakh: 18.0 },
    ])
    client.getEVModelsWithMeta.mockResolvedValueOnce({
      models: [{ id: 1, model_name: 'EV 1', ex_showroom_price_lakh: 12.0 }],
      excludedNullCount: 3,
    })

    renderInput()
    await user.type(screen.getByLabelText(/Max price/i), '20')

    expect(
      await screen.findByText(/3 EV\(s\) excluded from this price filter/i)
    ).toBeInTheDocument()
    expect(client.getEVModelsWithMeta).toHaveBeenCalledWith({ price_max: 20 })
  })
})
