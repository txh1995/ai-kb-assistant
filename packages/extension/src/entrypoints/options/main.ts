import '../../assets/global.css';
import { createApp } from 'vue';
import OptionsPage from './OptionsPage.vue';
import { installTooltips } from '../../lib/tooltip';

const app = createApp(OptionsPage);
installTooltips(app);
app.mount('#app');
