import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import Auth from './Auth';
import './styles.css';
import './research.css';
import './analysis.css';

createRoot(document.getElementById('root')!).render(<StrictMode><Auth /></StrictMode>);
